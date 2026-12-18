MAX_MONEY=21_000_000 * 100_000_000
COIN=100_000_000
HALVING_INTERVAL=210_000
TARGET_SPACING=600
RETARGET_INTERVAL=10
POW_LIMIT=(1 << 255)-1
GENESIS_BITS=0x207fffff

def subsidy(height):
    halvings=height//HALVING_INTERVAL
    return 0 if halvings>=64 else (50*COIN)>>halvings

def expected_bits(height, previous_bits, timestamps):
    if height % RETARGET_INTERVAL: return previous_bits
    if len(timestamps)<RETARGET_INTERVAL: return previous_bits
    actual=max(TARGET_SPACING*RETARGET_INTERVAL//4, min(TARGET_SPACING*RETARGET_INTERVAL*4, timestamps[-1]-timestamps[-RETARGET_INTERVAL]))
    old=(previous_bits & 0x007fffff) << (8*((previous_bits>>24)-3))
    new=min(POW_LIMIT, old*actual//(TARGET_SPACING*RETARGET_INTERVAL))
    from .block import bits_from_target
    return bits_from_target(new)
