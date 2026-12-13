"""Block of the DU that a UE left because of its uplink (phase 6, Ali 13 Dec 2026; E2E_NOISE_BLOCK=on).

The rules of the xApp block the left DU for a fixed 300 s (deg_block_s), because the xApp cannot see when the uplink of that DU is
good again. The joint controller reads the uplink noise of both DUs (noise.py). At the handover:
  1. noise of the left DU at least noise_db above its quiet value: the DU is blocked until its noise is noise_db below the
     value at the handover for noise_s seconds. No time limit: the block ends when the cause ends.
  2. else, the new DU is as strong as the left DU or stronger: no block. It is a normal change of the cell; coverage needs
     3 dB for the way back.
  3. else (no noise seen, or no noise data): a timer, left_block_s. If the UE leaves the same DU again less than left_block_s
     after the block ended, the timer doubles (at most deg_block_s), as the block of a full PSA (C2).
If the noise data stop during a block of case 1, the timer of case 3 counts from the handover.
Start values: noise_db 6, noise_s 5, left_block_s 60."""
from .radio import RadioMem


class LeftDuMem(RadioMem):
    def __init__(self, noise, cfg):
        super().__init__()
        self.noise, self.cfg = noise, cfg
        self.open_db, self.low_since = None, None     # case 1: open at this noise; below it since
        self.len_s, self.ended = 0.0, None            # case 3: last timer; end of the last block (DU, time)

    def set_block(self, du, t, gap, cfg):
        now, quiet, base = self.noise.now(du, t), self.noise.quiet(du), cfg["left_block_s"]
        self.open_db = self.low_since = None
        if now is not None and quiet is not None and now >= quiet + cfg["noise_db"]:
            self.open_db = now - cfg["noise_db"]
        elif gap >= 0:
            self.deg_block = None
            return
        if du != self.deg_block:        # else: the same handover still waits (hold), the rule asks again each second
            again = self.ended is not None and self.ended[0] == du and t - self.ended[1] < base
            self.len_s = min(2 * self.len_s, cfg["deg_block_s"]) if again else base
        self.deg_block, self.deg_block_until = du, t + self.len_s

    def block_left(self, du, t):
        if du is None or du != self.deg_block:
            return 0
        left, now = max(0.0, self.deg_block_until - t), self.noise.now(du, t)
        if self.open_db is not None and now is not None:
            if now > self.open_db:
                self.low_since = None
            elif self.low_since is None:
                self.low_since = t
            low = 0 if self.low_since is None else t - self.low_since
            left = max(0.0, self.cfg["noise_s"] - low)
        if left <= 0:
            self.ended, self.deg_block = (du, t), None
        return left

    def block_txt(self, left, t):
        now = self.noise.now(self.deg_block, t)
        if self.open_db is None or now is None:
            return super().block_txt(left, t)
        return f"noise {now:.1f} dB, open at {self.open_db:.1f} dB for {self.cfg['noise_s']:g} s"
