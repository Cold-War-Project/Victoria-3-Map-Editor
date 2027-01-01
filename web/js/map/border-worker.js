// Layer 3 ES-module Web Worker: extracts run-length-merged horizontal & vertical border segments
// for one 512x512 tile slice at a time (zero 59 MB full-map cloning, zero COOP/COEP headers).

let meta = { projectGen: -1, pstate: null, powner: null, ptype: null, none: -1 };

function classifyEdge(a, b, none, pstate, powner, ptype) {
  if (a === b) return 0;
  const aNone = a === none || a >= ptype.length;
  const bNone = b === none || b >= ptype.length;
  if (aNone || bNone) return 2;
  const ta = ptype[a], tb = ptype[b];
  const aLand = ta === 0, bLand = tb === 0;
  if (aLand !== bLand) return 3; // coastline (land vs sea/lake)
  if (aLand) {
    if (powner[a] !== powner[b]) return 3; // country border
    if (pstate[a] !== pstate[b]) return 2; // state border
    return 1; // province border
  }
  // Water vs water
  if (pstate[a] !== pstate[b]) return 2;
  return 1;
}

function extractTile(arr, tw, th, stride, none, pstate, powner, ptype) {
  const prov = [], state = [], owner = [];
  const push = (tier, x0, y0, x1, y1) => {
    if (tier === 1) prov.push(x0, y0, x1, y1);
    else if (tier === 2) state.push(x0, y0, x1, y1);
    else if (tier === 3) owner.push(x0, y0, x1, y1);
  };

  // Horizontal segments: boundary between row y and row y + 1 (at y + 1)
  for (let y = 0; y < th; y++) {
    const row = y * stride;
    const nxt = (y + 1) * stride;
    let curTier = 0, runX0 = 0;
    for (let x = 0; x < tw; x++) {
      const t = classifyEdge(arr[row + x], arr[nxt + x], none, pstate, powner, ptype);
      if (t !== curTier) {
        if (curTier) push(curTier, runX0, y + 1, x, y + 1);
        curTier = t;
        runX0 = x;
      }
    }
    if (curTier) push(curTier, runX0, y + 1, tw, y + 1);
  }

  // Vertical segments: boundary between col x and col x + 1 (at x + 1)
  for (let x = 0; x < tw; x++) {
    let curTier = 0, runY0 = 0;
    for (let y = 0; y < th; y++) {
      const idx = y * stride + x;
      const t = classifyEdge(arr[idx], arr[idx + 1], none, pstate, powner, ptype);
      if (t !== curTier) {
        if (curTier) push(curTier, x + 1, runY0, x + 1, y);
        curTier = t;
        runY0 = y;
      }
    }
    if (curTier) push(curTier, x + 1, runY0, x + 1, th);
  }

  return {
    prov: new Int16Array(prov),
    state: new Int16Array(state),
    owner: new Int16Array(owner),
  };
}

self.onmessage = (ev) => {
  const msg = ev.data;
  if (!msg) return;
  if (msg.type === "meta") {
    meta = {
      projectGen: msg.projectGen,
      pstate: msg.pstate,
      powner: msg.powner,
      ptype: msg.ptype,
      none: msg.none,
    };
    return;
  }
  if (msg.type === "tile") {
    if (msg.projectGen !== meta.projectGen || !meta.ptype) return;
    const arr = msg.is32 ? new Uint32Array(msg.sliceBuf) : new Uint16Array(msg.sliceBuf);
    const out = extractTile(arr, msg.tw, msg.th, msg.stride, meta.none, meta.pstate, meta.powner, meta.ptype);
    self.postMessage(
      {
        type: "tileDone",
        projectGen: msg.projectGen,
        seq: msg.seq,
        key: msg.key,
        tx: msg.tx,
        ty: msg.ty,
        tw: msg.tw,
        th: msg.th,
        prov: out.prov.buffer,
        state: out.state.buffer,
        owner: out.owner.buffer,
      },
      [out.prov.buffer, out.state.buffer, out.owner.buffer]
    );
  }
};
