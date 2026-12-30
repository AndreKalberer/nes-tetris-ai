-- Copy of nes_original/mesen_bridge.lua (main 34e1db4, screen-read NEXT box) plus pause/resume for one long game:
-- "S actsave B" applies input B like "action", then saves an emulator snapshot (checkpoint.mss) so a
-- killed game can continue; MESEN_BRIDGE_LOAD loads such a snapshot at power-on.
-- Game RAM is never written. The full input log from power-on is kept and checked afterwards by a fresh
-- exact replay from power-on with the ORIGINAL bridge (verify_batch.py).
-- Trusted local MesenCE bridge: controller inputs and read-only instrumentation.
-- The Python-generated entry script defines MESEN_BRIDGE_ROOT/TIMEOUT.
-- No game RAM writes, ROM patches, save-state restores, or frame skipping.
local root = assert(MESEN_BRIDGE_ROOT)
local timeout = MESEN_BRIDGE_TIMEOUT or 30
local sequence = 0
local stopped = false
local lastCommand = -1
local pipeIn, pipeOut = nil, nil
if MESEN_BRIDGE_PIPE_IN then
  pipeIn = assert(io.open(MESEN_BRIDGE_PIPE_IN, "rb"))
  pipeOut = assert(io.open(MESEN_BRIDGE_PIPE_OUT, "wb"))
end

local loadRef = nil
if MESEN_BRIDGE_LOAD then
  loadRef = emu.addMemoryCallback(function()
    if loadRef == nil then return end
    local f = assert(io.open(MESEN_BRIDGE_LOAD, "rb")); local data = f:read("*a"); f:close()
    local ref = loadRef; loadRef = nil
    emu.removeMemoryCallback(ref, emu.callbackType.exec, 0x0000, 0xFFFF)
    assert(emu.loadSavestate(data), "loadSavestate failed")
  end, emu.callbackType.exec, 0x0000, 0xFFFF)
end
local saveRef = nil
local function armSave()
  saveRef = emu.addMemoryCallback(function()
    if saveRef == nil then return end
    local ref = saveRef; saveRef = nil
    emu.removeMemoryCallback(ref, emu.callbackType.exec, 0x0000, 0xFFFF)
    local data = emu.createSavestate()
    local f = assert(io.open(root .. "checkpoint.mss.tmp", "wb")); f:write(data); f:close()
    os.remove(root .. "checkpoint.mss"); assert(os.rename(root .. "checkpoint.mss.tmp", root .. "checkpoint.mss"))
  end, emu.callbackType.exec, 0x0000, 0xFFFF)
end


local function publish(name, data)
  local temporary = root .. name .. ".tmp"
  local f = assert(io.open(temporary, "wb"))
  f:write(data); f:close()
  -- Windows readers can briefly hold a non-delete-sharing file handle.
  local deadline = os.time() + timeout
  repeat
    os.remove(root .. name)
    if os.rename(temporary, root .. name) then return end
  until os.time() > deadline
  error("atomic publication timed out: " .. name)
end

local function fail(reason)
  if stopped then return end
  stopped = true
  publish("error.json", string.format('{"sequence":%d,"reason":"%s"}', sequence, reason))
  emu.stop(2)
end

local function capture(command)
  -- Requested explicitly, never transferred on every frame.
  local pixels = emu.getScreenBuffer()
  local chunks = {}
  for i = 1, #pixels do chunks[i] = string.pack("<I4", pixels[i]) end
  publish("screen-" .. command .. ".argb", table.concat(chunks))
  publish("screen-" .. command .. ".png", emu.takeScreenshot())
  publish("capture.json", string.format('{"sequence":%d,"command":%d,"pixels":%d}', sequence, command, #pixels))
end

-- What a player can see in the NEXT box: lit/dark samples of the last completed frame
-- (the picture on screen), every pixel of x=192..223, y=112..143. Read from the rendered
-- image, not from RAM, so it lags RAM by the real render delay and is blank while the box
-- is hidden with Select. "Lit" = not (near) black; at glitched late-level palettes a block
-- may be only a faint highlight pixel.
-- One getScreenBuffer() call returns the same last completed frame that getPixel(x, y) reads
-- (index y*256+x+1); 1,024 separate getPixel calls per frame made the emulator ~9x slower.
local function previewSamples()
  local bits = {}
  local screen = emu.getScreenBuffer()
  for y = 112, 143 do
    for x = 192, 223 do
      local c = screen[y * 256 + x + 1]
      local sum = ((c >> 16) & 255) + ((c >> 8) & 255) + (c & 255)
      bits[#bits + 1] = sum > 12 and "1" or "0"
    end
  end
  return table.concat(bits)
end

emu.addEventCallback(function()
  if stopped then return end
  sequence = sequence + 1
  local values = {}
  for address = 0, 2047 do
    values[#values + 1] = string.format("%02x", emu.read(address, emu.memType.nesInternalRam))
  end
  local s = emu.getState()
  local request = string.format(
    '{"sequence":%d,"ram_hex":"%s","pc":%d,"cpu_cycle":%d,"video_frame":%d,"ppu_scanline":%d,"ppu_cycle":%d,"preview":"%s"}',
    sequence, table.concat(values), s["cpu.pc"], s["cpu.cycleCount"], s["frameCount"], s["ppu.scanline"], s["ppu.cycle"],
    previewSamples())
  if pipeOut then pipeOut:write(request .. "\n"); pipeOut:flush()
  else publish("request.json", request) end
  local deadline = os.time() + timeout
  while not stopped do
    local data = nil
    if pipeIn then
      -- C read yields the CPU; the Python host's independent idle watchdog
      -- terminates ONLY its own child if actions stop arriving. Host death
      -- closes the pipe, unblocking this read without an orphaned emulator.
      data = pipeIn:read("*l")
      if not data then fail("host_pipe_closed"); return end
    else
      local f = io.open(root .. "response.txt", "rb")
      if f then data = f:read("*a"); f:close() end
    end
    if data then
      if data:match("^quit") then stopped = true; emu.stop(0); return end
      local seq, kind, value = data:match("^(%d+) (%a+) (%d+)$")
      seq, value = tonumber(seq), tonumber(value)
      if seq == sequence and kind == "capture" and value ~= lastCommand then
        capture(value); lastCommand = value
      elseif seq == sequence and (kind == "action" or kind == "actsave") then
        if kind == "actsave" then armSave() end
        if not value or value > 255 then fail("invalid_controller_byte"); return end
        emu.setInput({a=value%2>=1,b=math.floor(value/2)%2>=1,
          select=math.floor(value/4)%2>=1,start=math.floor(value/8)%2>=1,
          up=math.floor(value/16)%2>=1,down=math.floor(value/32)%2>=1,
          left=math.floor(value/64)%2>=1,right=math.floor(value/128)%2>=1}, 0, 0)
        return
      end
    end
    if os.time() > deadline then fail("host_action_timeout"); return end
  end
end, emu.eventType.inputPolled)
