// The explorer's shared runtime, loaded before the page script and exposed as window.SOV.
// Everything here is offline: yjs, three and the icons are bundled; nothing is fetched.
import { openWorkspace, createWorkspace, LOCAL, Y } from './ws/workspace.js';
import { encodeFile, decodeFile } from './ws/format.js';
import { createSelection } from './core/selection.js';
import { createPalette } from './shell/palette.js';
import { icon, ICONS } from './ui/icons.js';

const SOV = {
  version: 1,
  ws: { open: openWorkspace, create: createWorkspace, LOCAL, encodeFile, decodeFile, Y },
  sel: createSelection(),
  palette: null,
  icon,
  ICONS,
};
if (typeof document !== 'undefined') SOV.palette = createPalette();
if (typeof window !== 'undefined') window.SOV = SOV;
export default SOV;
