// The icon set: a fixed subset of Lucide (ISC license), inlined as SVG so the page stays offline.
// Use icon('undo') for markup; every icon is decorative (aria-hidden), so the button keeps its own label.
import {
  Undo2, Redo2, ZoomIn, ZoomOut, Maximize, Plus, Group, Ungroup, Lock, LockOpen, Link2, Trash2, LayoutGrid,
  AlignLeft, AlignVerticalSpaceAround, Download, Upload, Lasso, MousePointer2, Hand, Play, Square, CheckCircle2,
  XCircle, MessageSquare, Zap, Search, Command, PanelRight, Map as MapIcon, Sparkles, ListChecks, Waypoints, BookOpen, Layers,
  History, FileDown, FileUp, Share2, Menu, X, ChevronRight, Expand, Shrink, Workflow, Network, Settings, Eye,
} from 'lucide';

const SET = {
  undo: Undo2, redo: Redo2, 'zoom-in': ZoomIn, 'zoom-out': ZoomOut, fit: Maximize, add: Plus, group: Group,
  ungroup: Ungroup, lock: Lock, unlock: LockOpen, connect: Link2, delete: Trash2, layout: LayoutGrid,
  align: AlignLeft, spacing: AlignVerticalSpaceAround, download: Download, upload: Upload, lasso: Lasso,
  select: MousePointer2, pan: Hand, run: Play, stop: Square, accept: CheckCircle2, reject: XCircle,
  respond: MessageSquare, trigger: Zap, search: Search, command: Command, inspector: PanelRight, minimap: MapIcon,
  ask: Sparkles, review: ListChecks, canvas: Waypoints, guides: BookOpen, layers: Layers, history: History,
  export: FileDown, import: FileUp, share: Share2, menu: Menu, close: X, next: ChevronRight, expand: Expand,
  collapse: Shrink, flow: Workflow, graph: Network, settings: Settings, view: Eye,
};

const attr = (o) => Object.entries(o).map(([k, v]) => `${k}="${String(v).replace(/"/g, '&quot;')}"`).join(' ');
function svg([tag, attrs, children = []]) {
  return `<${tag} ${attr(attrs)}>${children.map(svg).join('')}</${tag}>`;
}

const cache = new Map();
export function icon(name, size = 16) {
  const key = name + size;
  if (cache.has(key)) return cache.get(key);
  const node = SET[name];
  if (!node) return '';
  const [tag, attrs, children] = node;
  const out = svg([tag, { ...attrs, width: size, height: size, 'aria-hidden': 'true', focusable: 'false', class: 'ic' }, children]);
  cache.set(key, out);
  return out;
}
export const ICONS = Object.keys(SET);
