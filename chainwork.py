"""Small deterministic chainwork/fork-choice primitives for PBTC testing."""
from dataclasses import dataclass
from .consensus_math import block_proof, median_time_past

@dataclass(frozen=True)
class HeaderRecord:
    block_hash: str
    parent_hash: str | None
    height: int
    bits: int
    timestamp: int
    chainwork: int

class HeaderIndex:
    def __init__(self, pow_limit: int):
        self.pow_limit=pow_limit
        self.records: dict[str,HeaderRecord]={}
        self.children: dict[str,set[str]]={}
        self.active_tip: str | None=None

    def add(self, block_hash: str, parent_hash: str | None, height: int, bits: int, timestamp: int):
        if block_hash in self.records:
            return self.records[block_hash]
        if height==0:
            if parent_hash is not None or self.records:
                raise ValueError('genesis must be the first header and have no parent')
            work=block_proof(bits,pow_limit=self.pow_limit)
        else:
            parent=self.records.get(parent_hash)
            if parent is None:
                raise ValueError('unknown parent header')
            if height != parent.height+1:
                raise ValueError('non-contiguous header height')
            work=parent.chainwork+block_proof(bits,pow_limit=self.pow_limit)
        rec=HeaderRecord(block_hash,parent_hash,height,bits,timestamp,work)
        self.records[block_hash]=rec
        if parent_hash is not None:
            self.children.setdefault(parent_hash,set()).add(block_hash)
        if self.active_tip is None or work>self.records[self.active_tip].chainwork:
            self.active_tip=block_hash
        return rec

    def best_tip(self):
        return None if self.active_tip is None else self.records[self.active_tip]

    def active_path(self):
        if self.active_tip is None: return []
        path=[]; cur=self.records[self.active_tip]
        while cur:
            path.append(cur.block_hash)
            cur=self.records[cur.parent_hash] if cur.parent_hash is not None else None
        return list(reversed(path))

    def median_time_past(self, parent_hash: str, window: int=11):
        vals=[]; cur=self.records[parent_hash]
        while cur and len(vals)<window:
            vals.append(cur.timestamp)
            cur=self.records[cur.parent_hash] if cur.parent_hash is not None else None
        return median_time_past(vals,window)
