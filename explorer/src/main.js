// The explorer's shared runtime, loaded before the page script. The shell (explorer/workspace.js) owns window.SOV
// and keeps these keys when it installs. Everything is offline: yjs and the icons are bundled; nothing is fetched.
import { openWorkspace, createWorkspace, LOCAL, VERDICTS, Y } from './ws/workspace.js';
import { encodeFile, decodeFile } from './ws/format.js';
import { icon, ICONS } from './ui/icons.js';

const SOV = {
  version: 1,
  ws: { open: openWorkspace, create: createWorkspace, LOCAL, VERDICTS, encodeFile, decodeFile, Y },
  icon,
  ICONS,
};
if (typeof window !== 'undefined') window.SOV = SOV;
export default SOV;
