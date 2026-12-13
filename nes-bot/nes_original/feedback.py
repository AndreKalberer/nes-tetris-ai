"""Native-game feedback actions with approximate planning features.

Unlike the strict preview-audit controller, these actions mean 'try this target
pose with this fixed controller', not 'the predicted after-board will occur'.
Target misses and prediction differences are data, never simulated transitions.
"""
import os
import time
from dataclasses import replace

import numpy as np

from nes.actions import ActionRules,rotate_button
from nes.engine import CELLS,FPS,TYPE
from nes_original.env import Buttons,ObservationFault,from_game_bits
from nes_original.planner import proposals



# Research: NES_PLAN_LOG=path appends 'level height ms' per first plan of a piece.
_PLAN_LOG = open(os.environ['NES_PLAN_LOG'],'a',buffering=1) if os.environ.get('NES_PLAN_LOG') else None

PREVIEW_WAIT_LIMIT = 12   # frames to wait for the NEXT box picture before planning without it
PREVIEW_RETRY_LIMIT = 3   # the same, once the box has proved unreadable (covers a 2-frame Select hide)


class ControllerObservationError(ObservationFault):
    """Public observation cannot satisfy this controller's pose contract.

    This is a controller limitation, not an original-game crash diagnosis.
    RuntimeError intentionally reaches evaluate's durable controller-error path;
    ObservationFault types invalid orientation decode alongside invalid BCD.
    """


class FeedbackController:
    def __init__(self, *, fixed_reaction=False, selector=None, context_selector=None,tap_period=0,
                 no_softdrop_at_1g=False, no_softdrop_levels=(), nonactive_input=0,
                 stall_rescue_input=0, stall_rescue_after=120,
                 stall_rescue_fallback_input=0, stall_rescue_primary_frames=8, reaction_frames=3,
                 late_plan='replan', first_frame=None):
        self.fixed_reaction,self.selector = fixed_reaction,selector
        # first_frame: accept the first active observation of a new piece when it is
        # unambiguous (spawn pose of the piece the preview showed at lock), so the first
        # input lands on the first active frame instead of one frame later.
        if first_frame is None:
            import os
            first_frame = os.environ.get('NES_FIRST_FRAME') == '1'
        self.first_frame = first_frame
        self.expected_spawn = None
        self._preview_wait = 0
        self._preview_only_wait = False
        self._preview_gave_up = False
        self.preview_giveups = 0
        self._last_valid_next = None
        self.first_frame_spawns = 0
        # Blind first input (NES_BLIND_FIRST=1, needs first_frame): on the spawn frame the NEXT
        # picture still shows the old piece, so plan one-ply from what is visible, play that plan's
        # first input, and replan with the next piece as soon as its picture is drawn, continuing
        # the same button schedule.
        import os as _os_blind
        self.blind_first = self.first_frame and _os_blind.environ.get('NES_BLIND_FIRST') == '1'
        self._blind_now = False
        self.blind_replan = False
        self.blind_starts = self.blind_replans = self.blind_unresolved = 0
        # Neutral frames after the first stable active frame before the first input. Planning
        # time beyond max(1, reaction_frames) frames is charged as idle frames (one frame is the
        # normal observe-then-input step).
        if (isinstance(reaction_frames, bool) or not isinstance(reaction_frames, int)
                or not 0 <= reaction_frames <= 10):
            raise ValueError('Reaction frames must be an integer0..10')
        self.reaction_frames = reaction_frames
        # 'replan' discards an over-budget plan and replans from the new pose (v8c); 'keep' starts
        # it late by the planning time; 'retarget' keeps it too, but once the late frames have
        # passed it checks the chosen board is still reachable and replans only if it is not.
        if late_plan not in ('replan', 'keep', 'retarget'):
            raise ValueError("Late plan handling must be 'replan', 'keep' or 'retarget'")
        self.late_plan = late_plan
        self.context_selector = context_selector
        # Next-box flash (crash_model.HIDE_BOX): when the selector marks the chosen lock as safer
        # with the next box hidden, press Select on the first non-active frame after the lock
        # (box off for that lock's line-count frame) and again on the next piece's first active
        # frame (box back on). The preview was already seen; the bot reads nothing new.
        import os as _os
        self.hide_box = _os.environ.get('NES_HIDE_BOX') == '1'
        self.box_hidden = False
        self.hide_this_lock = False
        self.hide_presses = 0
        self._last_phase = None
        self.tap_period = tap_period
        self.no_softdrop_at_1g = bool(no_softdrop_at_1g)
        try:
            levels = tuple(no_softdrop_levels)
        except TypeError as error:
            raise ValueError('No-softdrop levels must be an iterable of integers29..255') from error
        if any(isinstance(level, bool) or not isinstance(level, int) or not 29 <= level <= 255
               for level in levels):
            raise ValueError('No-softdrop levels must be integers29..255; booleans are excluded')
        self.no_softdrop_levels = frozenset(levels)
        if (isinstance(nonactive_input, bool) or not isinstance(nonactive_input, int)
                or nonactive_input not in (0, 1, 2, 32, 64, 128)):
            raise ValueError('Nonactive input must be one legal native button byte0,1,2,32,64,128')
        self.nonactive_input = int(nonactive_input)
        self.nonactive_input_frames = 0
        if (isinstance(stall_rescue_input, bool) or not isinstance(stall_rescue_input, int)
                or stall_rescue_input not in (0, 1, 2, 32, 64, 128)):
            raise ValueError('Stall rescue input must be one legal native button byte0,1,2,32,64,128')
        if (isinstance(stall_rescue_after, bool) or not isinstance(stall_rescue_after, int)
                or not 1 <= stall_rescue_after <= 599):
            raise ValueError('Stall rescue threshold must be an integer1..599 frames')
        self.stall_rescue_input, self.stall_rescue_after = int(stall_rescue_input), stall_rescue_after
        if (isinstance(stall_rescue_fallback_input, bool) or not isinstance(stall_rescue_fallback_input, int)
                or stall_rescue_fallback_input not in (0, 1, 2, 32, 64, 128)):
            raise ValueError('Stall rescue fallback must be one legal native button byte0,1,2,32,64,128')
        if (isinstance(stall_rescue_primary_frames, bool) or not isinstance(stall_rescue_primary_frames, int)
                or not 1 <= stall_rescue_primary_frames <= 599):
            raise ValueError('Stall rescue primary duration must be an integer1..599 frames')
        if stall_rescue_fallback_input and (not stall_rescue_input
                or stall_rescue_after+stall_rescue_primary_frames > 599):
            raise ValueError('Configured fallback requires primary input and an escalation deadline<=599')
        self.stall_rescue_fallback_input = int(stall_rescue_fallback_input)
        self.stall_rescue_primary_frames = stall_rescue_primary_frames
        self.stall_rescue_attempts = self.stall_rescue_frames = 0
        self.stall_rescue_fallback_activations = self.stall_rescue_fallback_frames = 0
        self._reset_stall_window()
        self.rules = ActionRules(horizontal_period=tap_period, reaction_frames=reaction_frames)
        self.stage = None
        self.idle = 0
        self.plans = self.overruns = self.extra_idle_frames = 0
        self.top_out_audit_skips = 0; self._lock_near_top = False
        self.target_misses = self.proposal_board_differences = self.board_audit_failures = 0
        self.top_boundary_locks = 0
        self.piece_type_differences = 0
        self.planning_seconds = 0.0
        self.late_check = False
        self.late_checks = self.late_replans = 0
        self.miss_log = []   # first 200 target misses with what happened to that piece
        self._trace = []
        self._timed = 0.0          # compute seconds already charged inside this command()
        self._carry = 0.0          # transition() seconds waiting to be charged with the next command()
        self._deferred = None      # (frames left, buttons): a decision finished late, applied late
        self.busy_frames = 0
        self._invalid_pose_key = self._invalid_pose_frame = None
        self._observation_wait_orientation = None

    def _select(self,obs,plan):
        return (int(self.context_selector(obs,plan)) if plan and self.context_selector else
                int(self.selector(plan)) if plan and self.selector else
                int(plan.actions.heuristic.argmax()) if plan else 0)

    def start_plan(self,obs,plan,selected):
        if self.stage:
            raise RuntimeError('Cannot replace an in-progress target action')
        self.blind_replan = False
        self.plan,self.selected = plan,selected
        target = plan.actions.controls[selected] if plan else obs
        self.target_x,self.target_orientation = target.x,target.orientation
        self.before = obs
        self._trace.append(('plan',int(obs.x),int(obs.y),int(obs.orientation),int(target.x),int(target.orientation)))
        self.elapsed = self.horizontal = 0
        self.dropping = plan is None
        self.stage = 'active'
        self.above_board = False

    def _drop_button(self, obs):
        # At ordinary1G, gravity already advances each frame. This optional
        # input variation removes push-down points; it does not patch physics.
        # Retain Down while the signed initial soft timer is negative (0x80..
        # 0xFF), because Down cancels that timer and can change vertical motion.
        # Restrict this to ordinary fall-byte values too: the ROM's signed
        # comparison can skip natural gravity after a byte wrap/high value.
        enabled = self.no_softdrop_at_1g or obs.level in self.no_softdrop_levels
        # A selector may ask to keep Down for the current piece (crash_model.DOWN_OPTION).
        if enabled and getattr(self.context_selector, 'wants_down', False):
            enabled = False
        if (enabled and obs.level >= 29 and 0 <= obs.soft < 128
                and 0 <= obs.fall <= 127):
            return 0
        return int(Buttons.DOWN)

    def command(self,obs):
        """Real-time wrapper: the game never waits for the bot. Compute not already charged by the
        planning sites (observation parsing, audits, transitions) is charged here as frames in
        which the bot is busy: it sees nothing, sends neutral, and its finished decision lands late."""
        if self.fixed_reaction:
            return self._command_boxed(obs)
        if self._deferred is not None:
            left,held = self._deferred
            self.busy_frames += 1
            self._deferred = None if left <= 1 else (left-1,held)
            return held if left <= 1 else 0
        start = time.perf_counter()
        self._timed = 0.0
        buttons = self._command_boxed(obs)
        residual = time.perf_counter()-start-self._timed+self._carry
        self._carry = 0.0
        if residual > 1/FPS:
            late = int(np.ceil(residual*FPS))-1
            self._deferred = (late,buttons)
            self.busy_frames += 1
            self.extra_idle_frames += late
            return 0
        return buttons

    def _command_boxed(self,obs):
        buttons = self._command(obs)
        if not self.hide_box:
            return buttons
        from nes_original.env import Buttons
        select = 0
        if obs.phase == 1:
            if self.box_hidden:
                select = int(Buttons.SELECT)   # first active frame of the next piece: box back on
                self.box_hidden = False
                self.hide_this_lock = False
            elif self.stage is not None and getattr(self, 'plan', None) is not None:
                self.hide_this_lock = bool(getattr(self.context_selector, 'wants_hide', False))
        elif self._last_phase == 1 and self.hide_this_lock and not self.box_hidden and not obs.over:
            select = int(Buttons.SELECT)       # first frame after the lock: box off
            self.box_hidden = True
            self.hide_presses += 1
        self._last_phase = obs.phase
        return buttons | select

    def _command(self,obs):
        if self.stall_rescue_input and obs.phase == 1:
            self._reset_stall_window()
        if obs.phase != 1:
            self._invalid_pose_key = self._invalid_pose_frame = None
            if self.stage == 'observation_wait':
                self._observation_wait_orientation = None
        if self.idle:
            self.idle -= 1
            self.extra_idle_frames += 1
            return self._nonactive_button(obs) if obs.phase != 1 else 0
        if obs.phase != 1:
            return self._nonactive_button(obs)
        if not self._active_pose_ready(obs, preview=self.stage in (None, 'observation_wait')):
            self._wait_for_observation()
            return 0
        if self.stage in ('settle', 'observation_wait'):
            return 0
        if self.stage is None:
            start = time.perf_counter()
            plan = proposals(obs,self.rules,board_input=True)
            selected = self._select(obs,plan)
            elapsed = time.perf_counter()-start
            self._timed += elapsed
            self.plans += 1
            self.planning_seconds += elapsed
            if _PLAN_LOG:
                filled = np.asarray(obs.board).any(axis=1)
                height = 0 if not filled.any() else 20-int(np.argmax(filled))
                _PLAN_LOG.write(f'{obs.level} {height} {elapsed*1000:.2f}\n')
            if elapsed > max(1, self.reaction_frames)/FPS:
                self.overruns += 1
                if not self.fixed_reaction:
                    if self.late_plan in ('keep', 'retarget'):
                        # This frame plus idle frames: the planning time past the first frame.
                        self.start_plan(obs,plan,selected)
                        self._mark_blind()
                        self.idle = max(0,int(np.ceil(elapsed*FPS))-2)
                        self.extra_idle_frames += 1
                        self.late_check = self.late_plan == 'retarget' and plan is not None
                        return 0
                    self.idle = max(0,int(np.ceil(elapsed*FPS))-1)
                    self.extra_idle_frames += 1
                    return 0
            self.start_plan(obs,plan,selected)
            self._mark_blind()
        elif self.blind_replan and self.stage == 'active':
            # The plan so far was made without the next piece. Once its picture is drawn, plan
            # again from the current pose with the schedule continuing where it is.
            if self._valid_orientation(getattr(obs,'next_orientation',None)):
                self.blind_replan = self.late_check = False
                self.blind_replans += 1
                start = time.perf_counter()
                rules = replace(self.rules,start_frame=self.elapsed)
                fresh = proposals(obs,rules,board_input=True)
                if fresh is not None:
                    selected = self._select(obs,fresh)
                    self.plan,self.selected = fresh,selected
                    # The blind plan may have aimed at the spawn pose and started dropping; the new
                    # target has to be navigated to (dropping on would land the piece at spawn).
                    self.dropping = False
                    target = fresh.actions.controls[selected]
                    self.target_x,self.target_orientation = target.x,target.orientation
                    self.before = obs
                    self._trace.append(('replan',self.elapsed,bool(self.dropping),int(obs.x),int(obs.y),
                                        int(obs.orientation),int(target.x),int(target.orientation)))
                elapsed = time.perf_counter()-start
                self._timed += elapsed
                self.plans += 1
                self.planning_seconds += elapsed
                if elapsed > 1/FPS and not self.fixed_reaction:
                    # Late like any over-budget plan: idle, then check the board is still reachable.
                    self.overruns += 1
                    self.idle = max(0,int(np.ceil(elapsed*FPS))-2)
                    self.extra_idle_frames += 1
                    self.late_check = self.late_plan == 'retarget' and fresh is not None
                    self._trace.append(('replan_overrun',self.idle))
                    return 0
            elif self.elapsed >= PREVIEW_WAIT_LIMIT:
                self.blind_replan = False   # picture never came: finish the one-ply plan
                self.blind_unresolved += 1
        elif self.late_check and self.stage == 'active':
            # First input frame of a late plan: the piece has fallen meanwhile. Keep the chosen
            # board if the current pose still reaches it, else choose again from here.
            self.late_check = False
            self.late_checks += 1
            self._trace.append(('late',int(obs.x),int(obs.y),int(obs.orientation)))
            start = time.perf_counter()
            target = self.plan.actions.boards[self.selected] != 0
            fresh = proposals(obs,self.rules,board_input=True)
            if fresh is not None:
                same = [i for i,board in enumerate(fresh.actions.boards)
                        if np.array_equal(np.asarray(board) != 0, target)]
                self.stage = None
                if same:
                    self.start_plan(obs,fresh,same[0])
                else:
                    self.late_replans += 1
                    self.start_plan(obs,fresh,self._select(obs,fresh))
                elapsed = time.perf_counter()-start
                self._timed += elapsed
                self.planning_seconds += elapsed
                if elapsed > 1/FPS and not self.fixed_reaction:
                    self.overruns += 1
                    self.idle = max(0,int(np.ceil(elapsed*FPS))-2)
                    self.extra_idle_frames += 1
                    return 0
        frame = self.elapsed
        self.elapsed += 1
        if frame < self.reaction_frames:
            return 0
        navigation = frame-self.reaction_frames
        if TYPE[obs.orientation] != TYPE[self.target_orientation]:
            self.piece_type_differences += 1
            self.dropping = True
        if navigation >= 48 or self.dropping:
            self.dropping = True
            return self._drop_button(obs)
        # Horizontal changes at most once every six native frames. Rotation
        # pulses at most once every four. Own pending input must settle before
        # treating a target as reached. All remaining physics are original code.
        if self.tap_period:
            self.horizontal = (int(Buttons.LEFT if obs.x>self.target_x else
                                   Buttons.RIGHT if obs.x<self.target_x else 0)
                               if navigation%self.tap_period == 0 else 0)
        elif navigation%6 == 0:
            self.horizontal = int(Buttons.LEFT if obs.x>self.target_x else
                                  Buttons.RIGHT if obs.x<self.target_x else 0)
        rotation = 0
        if obs.orientation != self.target_orientation and navigation%4 == 0:
            rotation = from_game_bits(rotate_button(obs.orientation,self.target_orientation))
        if (obs.x == self.target_x and obs.orientation == self.target_orientation
                and not self.horizontal and not obs.pending&3 and not obs.previous&3):
            self.dropping = True
            return self._drop_button(obs)
        return self.horizontal|rotation

    def _mark_blind(self):
        if self._blind_now:
            self._blind_now = False
            self.blind_replan = True
            self.blind_starts += 1

    @staticmethod
    def _valid_orientation(value):
        return (isinstance(value, (int, np.integer)) and not isinstance(value, (bool, np.bool_))
                and 0 <= int(value) < len(TYPE))

    def _active_pose_ready(self, obs, *, preview=False):
        # Guard only indices actually used by TYPE/CELLS/proposal enumeration.
        # No extra XY, geometry, RAM, CPU, or crash heuristics are introduced.
        orientation = getattr(obs, 'orientation', None)
        self._preview_only_wait = False
        invalid = []
        if not self._valid_orientation(orientation):
            invalid.append(('orientation', repr(orientation)))
        if preview:
            next_orientation = getattr(obs, 'next_orientation', None)
            if (isinstance(next_orientation, (int, np.integer)) and not isinstance(next_orientation, bool)
                    and int(next_orientation) == -1 and not invalid):
                # The NEXT box is blank or still showing the old picture: wait for it, as a
                # player would (pose is fine, so no stability re-check: 1 frame cost only).
                if self.blind_first and self._preview_wait == 0 and not self._preview_gave_up:
                    self._blind_now = True   # spawn frame: plan without the next piece now
                    return True
                self._preview_wait += 1
                limit = (PREVIEW_RETRY_LIMIT if self._preview_gave_up else PREVIEW_WAIT_LIMIT)
                if self._preview_wait <= limit:
                    self._preview_only_wait = True
                    return False
                # Still nothing drawn (e.g. a glitched late-level palette makes the blocks
                # black): a player would play without the next piece. Plan one-ply, and on
                # later pieces wait only briefly before doing the same.
                self._preview_gave_up = True
                self.preview_giveups += 1
                return True
            self._preview_wait = 0
            self._blind_now = False
            if self._valid_orientation(next_orientation):
                self._last_valid_next = int(next_orientation)
                self._preview_gave_up = False
            if not self._valid_orientation(next_orientation):
                invalid.append(('next_orientation', repr(next_orientation)))
        if not invalid:
            self._invalid_pose_key = self._invalid_pose_frame = None
            return True
        frame = getattr(obs, 'frames', None)
        if isinstance(frame, bool) or not isinstance(frame, int) or frame < 0:
            raise ControllerObservationError('Invalid active orientation without an ordered public frame: '+repr(invalid))
        key = tuple(invalid)
        if (key == self._invalid_pose_key and self._invalid_pose_frame is not None
                and frame > self._invalid_pose_frame):
            raise ControllerObservationError('Invalid active orientation persisted across distinct public frames: '+repr(invalid))
        self._invalid_pose_key, self._invalid_pose_frame = key, frame
        return False

    def _wait_for_observation(self):
        if self._preview_only_wait:
            return   # only the NEXT picture is pending; keep the stage so the next frame can plan
        if self.stage is None:
            # There is no preceding plan to audit; still prevent evaluate from
            # treating this invalid active flag as a settled target boundary.
            self.stage = 'observation_wait'
            self._observation_wait_orientation = None
        elif self.stage in ('entry', 'settle'):
            self.stage = 'settle'
            self.spawn_orientation = None

    def _reset_stall_window(self):
        self._stall_key = self._stall_start_frame = self._stall_last_frame = None
        self._stall_activated = False
        self._stall_fallback_activated = False
        self._stall_last_rescue_frame = None

    def _stall_button(self, obs):
        """Legal timing strategy on unchanged public state, not a crash verdict."""
        frame = getattr(obs, 'frames', None)
        if isinstance(frame, bool) or not isinstance(frame, int) or frame < 0:
            self._reset_stall_window()
            return None
        try:
            key = (obs.phase, obs.orientation, obs.x, obs.y, obs.level, obs.lines,
                   obs.placements, obs.score, obs.board.tobytes())
        except (AttributeError, TypeError, ValueError):
            self._reset_stall_window()
            return None
        if self._stall_last_frame is not None and frame < self._stall_last_frame:
            self._reset_stall_window()
            return None
        if key != self._stall_key:
            self._reset_stall_window()
            self._stall_key = key
            self._stall_start_frame = self._stall_last_frame = frame
            return None
        self._stall_last_frame = frame
        elapsed = frame-self._stall_start_frame
        if elapsed < self.stall_rescue_after:
            return None
        if not self._stall_activated:
            self._stall_activated = True
            self.stall_rescue_attempts += 1
        fallback = (self.stall_rescue_fallback_input != 0
                    and elapsed >= self.stall_rescue_after+self.stall_rescue_primary_frames)
        if fallback and not self._stall_fallback_activated:
            self._stall_fallback_activated = True
            self.stall_rescue_fallback_activations += 1
        if frame != self._stall_last_rescue_frame:
            # Total rescue frames includes fallback; fallback_frames is a subset.
            self.stall_rescue_frames += 1
            if fallback:
                self.stall_rescue_fallback_frames += 1
            self._stall_last_rescue_frame = frame
        return self.stall_rescue_fallback_input if fallback else self.stall_rescue_input

    def _nonactive_button(self, obs):
        # Count all calls routed to this profile, including default neutral0.
        # Active settling/reaction/navigation/drop never call this method.
        self.nonactive_input_frames += 1
        if self.stall_rescue_input:
            rescue = self._stall_button(obs)
            if rescue is not None:
                return rescue
        return self.nonactive_input

    def transition(self,before,after):
        if self.fixed_reaction:
            return self._transition(before,after)
        start = time.perf_counter()
        try:
            return self._transition(before,after)
        finally:
            self._carry += time.perf_counter()-start

    def _transition(self,before,after):
        if after.phase == 1 and not after.over:
            if not self._active_pose_ready(after, preview=self.stage == 'observation_wait'):
                self._wait_for_observation()
                return
        else:
            self._invalid_pose_key = self._invalid_pose_frame = None
        if self.stage == 'observation_wait':
            if after.phase == 1 and not after.over:
                if self._observation_wait_orientation != after.orientation:
                    self._observation_wait_orientation = after.orientation
                    return
                self.stage = None
                self._observation_wait_orientation = None
            else:
                self._observation_wait_orientation = None
            return
        if (self.stage == 'active' and getattr(before, 'spawn_predicted', False) and before.phase == 1
                and after.phase not in (1, 2)):
            # The predicted spawn did not happen (the piece is not on screen): drop that plan, wait for it.
            self.stage = 'entry'
            self.blind_replan = False
            self.spawn_mispredicts = getattr(self, 'spawn_mispredicts', 0)+1
            if os.environ.get('NES_SPAWN_LOG'):
                with open(os.environ['NES_SPAWN_LOG'], 'a') as log:
                    log.write('mispredict level=%d placements=%d\n' % (int(after.level), int(after.placements)))
            return
        if self.stage == 'active' and before.phase == 1 and after.phase != 1:
            if after.phase != 2:
                raise AssertionError('Original game left active control without lock phase')
            self.stage = 'entry'
            self.expected_spawn = (before.next_orientation if before.next_orientation >= 0
                                   else self._last_valid_next)
            if (after.x,after.orientation) != (self.target_x,self.target_orientation):
                self.target_misses += 1
                if len(self.miss_log) < 200:
                    self.miss_log.append(dict(level=int(after.level),placements=int(after.placements),
                        landed=(int(after.x),int(after.orientation)),target=(int(self.target_x),int(self.target_orientation)),
                        elapsed=self.elapsed,dropping=bool(self.dropping),trace=list(self._trace)))
                    if os.environ.get('NES_MISS_LOG'):
                        import json
                        with open(os.environ['NES_MISS_LOG'],'a') as f:
                            f.write(json.dumps(self.miss_log[-1])+'\n')
            self._trace = []
            if not self._valid_orientation(after.orientation):
                raise ControllerObservationError('Invalid locked orientation: '+repr(after.orientation))
            self.above_board = any(after.y+dy<0 for dx,dy in CELLS[after.orientation])
            self._lock_near_top = any(after.y+dy<=1 for dx,dy in CELLS[after.orientation])
        if self.stage == 'entry' and after.phase == 1 and not after.over:
            # Saved player RAM copies phase before orientation. A PPU boundary
            # can expose a new active flag with the old piece ID. Require two
            # consecutive matching active orientations before the next choice.
            self.spawn_orientation = after.orientation
            self.stage = 'settle'
            seen = getattr(after, 'fresh_spawn', None)   # delay mode: judged on the frame on screen
            fresh = after.orientation == self.expected_spawn and (
                bool(seen) if seen is not None else (after.x == 5 and after.y == 0 and after.fall == 0))
            if not (self.first_frame and fresh):
                return
            self.first_frame_spawns += 1
        if self.stage == 'settle':
            if after.phase == 2:
                if not self._valid_orientation(after.orientation):
                    raise ControllerObservationError('Invalid locked orientation during settling: '+repr(after.orientation))
                self.above_board |= any(after.y+dy<0 for dx,dy in CELLS[after.orientation])
                self.stage = 'entry'
                return
            if after.phase == 1 and after.orientation != self.spawn_orientation:
                self.spawn_orientation = after.orientation
                return
        if ((self.stage == 'settle' and after.phase == 1) or
                (self.stage in ('entry','settle') and after.over)):
            old = self.before
            # The NES line counter wraps 25599 -> 0 (about lap 7.6 of an uncapped game).
            placed,cleared = after.placements-old.placements,(after.lines-old.lines)%25600
            expected = int(old.board.sum()) + 4*placed - 10*cleared
            if self.above_board:
                # Original program can write above-screen cells outside the
                # visible 200-byte board. Preserve and count this NES quirk.
                self.top_boundary_locks += 1
            elif int(after.board.sum()) != expected:
                self.board_audit_failures += 1
                # A piece locked at the top of a full stack (or the game-over frame itself) leaves cells
                # overlapping, so the count is off: that is the top-out arriving, not a controller fault.
                # Do not stop the bot; the game reports the real game over a few frames later.
                near_top = bool(after.over or old.board[:3].any() or after.board[:3].any() or self._lock_near_top)
                if os.environ.get('NES_AUDIT_LOG'):
                    import json
                    with open(os.environ['NES_AUDIT_LOG'],'a') as f:
                        f.write(json.dumps(dict(placements=[int(old.placements),int(after.placements)],lines=[int(old.lines),int(after.lines)],
                            levels=[int(old.level),int(after.level)],sum_old=int(old.board.sum()),sum_after=int(after.board.sum()),expected=expected,
                            old_board=old.board.astype(int).tolist(),after_board=after.board.astype(int).tolist(),
                            phase=[int(old.phase),int(after.phase)],over=bool(after.over),stage=self.stage,near_top=near_top))+'\n')
                if near_top:
                    self.top_out_audit_skips += 1
                    self.stage = None
                    return
                raise AssertionError('Native board occupancy/line/placement accounting diverged')
            if self.plan and not np.array_equal(after.board,self.plan.actions.boards[self.selected] != 0):
                self.proposal_board_differences += 1
            self.stage = None

    def stats(self):
        return dict(plans=self.plans,planning_seconds=self.planning_seconds,
            planning_overruns=self.overruns,busy_frames=self.busy_frames,extra_idle_frames=self.extra_idle_frames,
            runtime_latency_charged=not self.fixed_reaction,target_misses=self.target_misses,
            first_frame=self.first_frame,first_frame_spawns=self.first_frame_spawns,
            proposal_board_differences=self.proposal_board_differences,
            board_audit_failures=self.board_audit_failures,top_out_audit_skips=self.top_out_audit_skips,top_boundary_locks=self.top_boundary_locks,
            piece_type_differences=self.piece_type_differences,
            action_interface='Native feedback targets; approximate proposal features',
            reaction_frames=self.reaction_frames,late_plan=self.late_plan,
            late_checks=self.late_checks,late_replans=self.late_replans,
            preview_giveups=self.preview_giveups,blind_first=self.blind_first,blind_starts=self.blind_starts,
            blind_replans=self.blind_replans,blind_unresolved=self.blind_unresolved,miss_log=self.miss_log,hide_box=self.hide_box,hide_presses=self.hide_presses,navigation_frames=48,horizontal_change_period=6 if not self.tap_period else 1,
            horizontal_pulse_period=self.tap_period,rotation_period=4,
            no_softdrop_at_1g=self.no_softdrop_at_1g,
            no_softdrop_levels=sorted(self.no_softdrop_levels),
            nonactive_input=self.nonactive_input,
            nonactive_input_frames=self.nonactive_input_frames,
            stall_rescue_input=self.stall_rescue_input,
            stall_rescue_after=self.stall_rescue_after,
            stall_rescue_attempts=self.stall_rescue_attempts,
            stall_rescue_frames=self.stall_rescue_frames,
            stall_rescue_fallback_input=self.stall_rescue_fallback_input,
            stall_rescue_primary_frames=self.stall_rescue_primary_frames,
            stall_rescue_fallback_activations=self.stall_rescue_fallback_activations,
            stall_rescue_fallback_frames=self.stall_rescue_fallback_frames)
