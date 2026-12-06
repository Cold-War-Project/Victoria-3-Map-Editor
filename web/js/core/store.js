// The page's shared state: every value more than one part of the page reads or changes lives on S
// (S.D is the map data, S.editOn whether Edit mode is on, ...). Each feature sets its own starting
// values in its setup().
export const S = {};
