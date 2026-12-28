import { App } from '@modelcontextprotocol/ext-apps';

export type Mode = 'headless' | 'interactive';
export type View = 'logs' | 'preview' | 'split';
export type Part = {
  id: string;
  name: string;
  positions: string;
  indices: string;
  color?: string;
};
export type Snapshot = {
  status: 'ready' | 'limited' | 'empty' | 'offline' | 'error' | 'starting' | 'needs_attention';
  mode: Mode;
  file?: string;
  scene?: string;
  revision?: string;
  detail?: string;
  objects?: Part[];
  logs?: string;
};
type Reply = {
  _meta?: Record<string, unknown>;
  structuredContent?: unknown;
  isError?: boolean;
  content?: {type: string; text?: string}[];
};

const local = window.parent === window && location.protocol === 'http:' &&
  ['localhost', '127.0.0.1', '[::1]'].includes(location.hostname) &&
  location.pathname.startsWith('/workspace/');

export const initialView: View = local && location.hash === '#logs' ? 'logs' : 'preview';

export async function connect(onClose: () => void, applyTheme: (theme?: string) => void) {
  const app = new App({name: 'Blender Engineering', version: '0.8.0'}, {});
  if (!local) {
    app.onhostcontextchanged = context => applyTheme(context.theme);
    app.onteardown = () => { onClose(); return {}; };
    await app.connect();
    applyTheme(app.getHostContext()?.theme);
  } else {
    document.documentElement.dataset.browser = 'true';
  }

  async function call(name: string, args: Record<string, string>): Promise<Snapshot> {
    let reply: Reply;
    if (local) {
      const response = await fetch('./' + name, {
        method: 'POST',
        headers: {'Content-Type': 'application/json'},
        body: JSON.stringify(args),
        cache: 'no-store',
        redirect: 'error',
        credentials: 'omit',
        signal: AbortSignal.timeout(120000)
      });
      if (!response.ok) throw new Error('The local workspace is unavailable. Reopen it from Blender Engineering.');
      reply = await response.json();
    } else {
      reply = await app.callServerTool({name, arguments: args}, {timeout: 120000});
    }
    const data = reply._meta?.workspace ?? reply.structuredContent;
    if (reply.isError || !data || typeof data !== 'object' || !('status' in data)) {
      throw new Error(reply.content?.find(item => item.type === 'text')?.text || 'Could not read the Blender session.');
    }
    return data as Snapshot;
  }
  return {
    state: (since: string, view: View) => call('blender_workspace_state',
      since && view !== 'logs' ? {since, view} : {view}),
    switchMode: (mode: Mode) => call('blender_workspace_mode', {mode}),
    dispose: () => { if (!local) void app.close(); }
  };
}
export type Bridge = Awaited<ReturnType<typeof connect>>;
