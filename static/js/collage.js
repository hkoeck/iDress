/* Places an outfit's pieces on a three-column grid without holes.
   Pieces are placed first-fit, then grow into the free cells around them.
   `grow: false` pieces (the add tile) only grow when nothing else can. */



const COLUMNS = 3;

/* Rare combinations cannot be packed at full size: shrink the last large piece
   and try again. Single cells always pack, so this ends. */
export function collageLayout(pieces) {
  const sizes = pieces.map((piece) => ({ ...piece }));
  for (;;) {
    const layout = pack(sizes);
    const rows = Math.max(0, ...layout.map((p) => p.y + p.h));
    const area = layout.reduce((sum, p) => sum + p.w * p.h, 0);
    if (area === rows * COLUMNS) return layout;
    const large = sizes.findLast((piece) => piece.w > 1 || piece.h > 1);
    if (!large) return layout;
    if (large.w > 1) large.w = 1;
    else large.h = 1;
  }
}

function pack(pieces) {
  const taken = new Set();
  const key = (x, y) => x + "," + y;
  const free = (x, y, w, h) => {
    if (x < 0 || x + w > COLUMNS) return false;
    for (let row = y; row < y + h; row++) {
      for (let col = x; col < x + w; col++) if (taken.has(key(col, row))) return false;
    }
    return true;
  };
  const mark = (x, y, w, h) => {
    for (let row = y; row < y + h; row++) {
      for (let col = x; col < x + w; col++) taken.add(key(col, row));
    }
  };

  const placed = pieces.map((piece) => {
    for (let y = 0; ; y++) {
      for (let x = 0; x + piece.w <= COLUMNS; x++) {
        if (free(x, y, piece.w, piece.h)) {
          mark(x, y, piece.w, piece.h);
          return { x, y, w: piece.w, h: piece.h, grow: piece.grow !== false };
        }
      }
    }
  });
  const rows = Math.max(0, ...placed.map((p) => p.y + p.h));

  const growOnce = (p) => {
    if (p.y + p.h < rows && free(p.x, p.y + p.h, p.w, 1)) {
      mark(p.x, p.y + p.h, p.w, 1);
      p.h += 1;
      return true;
    }
    if (free(p.x + p.w, p.y, 1, p.h)) {
      mark(p.x + p.w, p.y, 1, p.h);
      p.w += 1;
      return true;
    }
    if (free(p.x - 1, p.y, 1, p.h)) {
      mark(p.x - 1, p.y, 1, p.h);
      p.x -= 1;
      p.w += 1;
      return true;
    }
    return false;
  };
  const byPreference = [...placed].reverse().sort((a, b) => Number(b.grow) - Number(a.grow));
  for (let changed = true; changed;) {
    changed = false;
    for (const piece of byPreference) {
      if (growOnce(piece)) { changed = true; break; }
    }
  }
  return placed.map(({ x, y, w, h }) => ({ x, y, w, h }));
}

export const collageStyle = ({ x, y, w, h }) =>
  "grid-column:" + (x + 1) + " / span " + w + ";grid-row:" + (y + 1) + " / span " + h;

/* The collage grows by one row height per row instead of squeezing every look
   into the same square. A fixed aspect-ratio with rows that need more height
   than it gives makes Safari widen the grid to keep the ratio, so the pieces
   spill sideways over the next look. Up to three rows keep the square. */
export const collageBoxStyle = (layout) => {
  const rows = Math.max(3, ...layout.map((p) => p.y + p.h));
  return "aspect-ratio:" + COLUMNS + " / " + (rows * 1.05).toFixed(2);
};
