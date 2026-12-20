import { useEffect, useRef, useState, type ReactNode } from 'react';
import { createRoot } from 'react-dom/client';
import { Box, Columns2, Eye, EyeOff, Grid2x2, Layers, Maximize, Minus, Moon, Plus, RotateCcw, Sun, X } from 'lucide-react';
import { connect, initialView, type Bridge, type Snapshot, type View } from './bridge';
import { createViewport } from './viewport';

function IconButton({title, children, action, pressed}: {
  title: string; children: ReactNode; action: () => void; pressed?: boolean;
}) {
  return <button title={title} aria-label={title} aria-pressed={pressed} onClick={action}>{children}</button>;
}
function message(error: unknown) {
  return error instanceof Error ? error.message : 'The session could not be reached.';
}

function LogPane({text}: {text: string}) {
  const pane = useRef<HTMLPreElement>(null);
  const follow = useRef(true);
  useEffect(() => {
    if (follow.current && pane.current) pane.current.scrollTop = pane.current.scrollHeight;
  }, [text]);
  return <pre ref={pane} className="logs" aria-label="Verbose logs" tabIndex={0}
    onScroll={({currentTarget: el}) => {
      follow.current = el.scrollHeight - el.clientHeight - el.scrollTop < 20;
    }}>{text}</pre>;
}

const system = matchMedia('(prefers-color-scheme: dark)');
const wide = matchMedia('(min-width: 840px)');

function Workspace() {
  const surface = useRef<HTMLCanvasElement>(null);
  const compass = useRef<HTMLCanvasElement>(null);
  const view = useRef<ReturnType<typeof createViewport>>(null);
  const bridge = useRef<Bridge>(null);
  const revision = useRef('');
  const epoch = useRef(0);
  const [session, setSession] = useState<Snapshot>({status:'starting',mode:'headless'});
  const [loading, setLoading] = useState(false);
  const [layout, setLayout] = useState<View>(initialView);
  const layoutRef = useRef<View>(initialView);
  const [systemDark, setSystemDark] = useState(system.matches);
  const [hostTheme, setHostTheme] = useState<string>();
  const [override, setOverride] = useState<string>();
  const theme = override || hostTheme || (systemDark ? 'dark' : 'light');
  const [error, setError] = useState('');
  const [modeError, setModeError] = useState('');
  const [graphicsError, setGraphicsError] = useState('');
  const [retry, setRetry] = useState(0);
  const [selected, select] = useState('');
  const [hidden, setHidden] = useState(new Set<string>());
  const [grid, setGrid] = useState(true);
  const [sidebar, setSidebar] = useState(() => window.innerWidth >= 660);
  const [filter, setFilter] = useState('');
  const [objects, setObjects] = useState<{id: string; name: string}[]>([]);
  const model = useRef('');
  const loadingRef = useRef(false);
  const refresh = useRef<() => void>(() => {});

  function chooseLayout(next: View) {
    if (next === layoutRef.current) return;
    epoch.current++;
    layoutRef.current = next;
    setLayout(next);
    refresh.current();
  }
  useEffect(() => { document.documentElement.dataset.theme = theme; }, [theme]);
  useEffect(() => {
    const change = () => setSystemDark(system.matches);
    const resize = () => {
      if (!wide.matches && layoutRef.current === 'split') chooseLayout('preview');
    };
    system.addEventListener('change', change);
    wide.addEventListener('change', resize);
    return () => {
      system.removeEventListener('change', change);
      wide.removeEventListener('change', resize);
    };
  }, []);

  useEffect(() => {
    try { view.current = createViewport(surface.current!, compass.current!, select); }
    catch (error) { setGraphicsError(message(error)); }
    return () => view.current?.dispose();
  }, []);
  useEffect(() => view.current?.display(selected, hidden), [selected, hidden, objects]);
  useEffect(() => view.current?.setGrid(grid), [grid]);

  useEffect(() => {
    let closed = false;
    let inFlight = false;
    let timer = 0;
    const stop = () => {
      closed = true;
      window.clearTimeout(timer);
    };
    async function poll() {
      clearTimeout(timer);
      if (!bridge.current || closed || inFlight || loadingRef.current || document.hidden) return;
      const started = epoch.current;
      try {
        inFlight = true;
        const next = await bridge.current.state(revision.current, layoutRef.current);
        if (closed || started !== epoch.current) return;
        const {objects: parts, ...meta} = next;
        setSession(previous => (parts || previous.revision !== meta.revision)
          ? meta : {...meta, detail: meta.detail || previous.detail});
        setError('');
        if (parts || ['offline','empty','needs_attention'].includes(next.status)) {
          const items = parts ?? [];
          const id = JSON.stringify([next.mode, next.file, next.scene]);
          const changed = model.current !== id;
          const valid = new Set(items.map(item => item.id));
          select(old => !changed && valid.has(old) ? old : '');
          setHidden(old => new Set(changed ? [] : [...old].filter(key => valid.has(key))));
          if (changed) setFilter('');
          model.current = id;
          setObjects(items.map(({id, name}) => ({id, name})));
          view.current?.update(items, id);
          revision.current = next.revision || '';
        }
      } catch (e) {
        if (!closed && started === epoch.current) setError(message(e));
      } finally {
        inFlight = false;
        if (!closed && !document.hidden && !loadingRef.current) {
          timer = window.setTimeout(poll, started === epoch.current ? 1500 : 0);
        }
      }
    }
    refresh.current = poll;
    connect(stop, value => { if (value && !closed) setHostTheme(value); }).then(client => {
      if (closed) { client.dispose(); return; }
      bridge.current = client;
      void poll();
    }).catch(e => { if (!closed) setError(message(e)); });
    document.addEventListener('visibilitychange', poll);
    return () => {
      stop();
      document.removeEventListener('visibilitychange', poll);
      bridge.current?.dispose();
      bridge.current = null;
    };
  }, [retry]);

  async function startSession() {
    if (!bridge.current || loadingRef.current) return;
    const mode = session.mode;
    loadingRef.current = true;
    epoch.current++;
    setLoading(true);
    setError('');
    setModeError('');
    try {
      const response = await bridge.current.switchMode(mode);
      if (['error', 'offline', 'needs_attention'].includes(response.status)) {
        throw new Error(response.detail || 'Could not start Blender.');
      }
      revision.current = '';
      setSession({mode, status:'starting'});
    } catch (e) {
      setModeError(message(e));
    } finally {
      loadingRef.current = false;
      setLoading(false);
      refresh.current();
    }
  }
  function toggle(id: string) {
    setHidden(old => {
      const next = new Set(old);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
    if (id === selected) select('');
  }
  const hasScene = ['ready','limited','empty'].includes(session.status);
  const logsOnly = layout === 'logs' && hasScene && !modeError && !error;
  const showPanel = sidebar && hasScene && !logsOnly;
  const waiting = !!loading || session.status === 'starting';
  const visible = objects.length - hidden.size;
  const title = session.scene || 'Blender Engineering';
  const hint = modeError || error || graphicsError || (waiting ? 'Connecting to Blender…' :
    session.detail || (!hasScene ? 'Blender is offline' : 'No visible geometry'));
  const showMessage = !!(error || modeError || graphicsError || !hasScene || !objects.length || !visible);
  return <main>
    <header>
      <img width="29" height="29" src={document.querySelector<HTMLLinkElement>('link[rel=icon]')!.href} alt="" />
      <h1 title={session.file || title} dir="auto">{title}</h1>
      <div className="modes" role="group" aria-label="Workspace view">
        <button aria-pressed={layout === 'logs'} onClick={() => chooseLayout('logs')}>Verbose logs</button>
        <button aria-pressed={layout === 'preview'} onClick={() => chooseLayout('preview')}>Preview</button>
        <IconButton title="Show logs and preview together" pressed={layout === 'split'}
          action={() => chooseLayout(layout === 'split' ? 'preview' : 'split')}><Columns2/></IconButton>
      </div>
      <IconButton title={theme === 'dark' ? 'Light theme' : 'Dark theme'}
        action={() => setOverride(theme === 'dark' ? 'light' : 'dark')}>
        {theme === 'dark' ? <Sun/> : <Moon/>}
      </IconButton>
      {hasScene && !logsOnly && <IconButton title="Layers" pressed={showPanel} action={() => setSidebar(!sidebar)}><Layers/></IconButton>}
    </header>
    <div className={'content ' + layout}>
      {(logsOnly || layout === 'split') && <LogPane text={session.logs || ''}/>}
      <section className="stage" aria-label="Model viewport" hidden={logsOnly}>
        <canvas className="model" ref={surface} aria-label="3D model" tabIndex={0}
          onKeyDown={e => {
            if (e.key === 'Escape') select('');
            if (e.key.toLowerCase() === 'f') view.current?.fit(selected);
          }}
          onDoubleClick={() => view.current?.fit(selected)}/>
        <div className="compass" hidden={!objects.length || !!graphicsError} role="group" aria-label="Orientation">
          <canvas ref={compass} width="140" height="140" aria-hidden="true"/>
          {['X','Y','Z'].map((axis, i) => <button key={axis} title={axis + ' axis · click again to reverse'}
            aria-label={axis + ' axis'} onClick={() => view.current?.orient(i)}>{axis}</button>)}
        </div>
        {hasScene && !!objects.length && !graphicsError && <div className="actions">
          <IconButton title="Zoom in" action={() => view.current?.zoom(1.25)}><Plus/></IconButton>
          <IconButton title="Zoom out" action={() => view.current?.zoom(.8)}><Minus/></IconButton>
          <IconButton title={selected ? 'Fit selection (F)' : 'Fit model (F)'} action={() => view.current?.fit(selected)}><Maximize/></IconButton>
          <IconButton title="Reset view" action={() => view.current?.fit('', true)}><RotateCcw/></IconButton>
          <IconButton title="Grid" pressed={grid} action={() => setGrid(!grid)}><Grid2x2/></IconButton>
        </div>}
        {showMessage && <div className="message" role="status">
          {!visible && !!objects.length && !error && !modeError && !graphicsError && !waiting
            ? <button className="primary" onClick={() => setHidden(new Set())}>Show all objects</button>
            : <>
              <span>{hint}</span>
              {modeError ? <button className="primary" onClick={() => setModeError('')}>Dismiss</button>
                : error ? <button className="primary" onClick={() => {
                setError('');
                if (bridge.current) refresh.current();
                else setRetry(n => n + 1);
              }}>Retry</button> :
              !hasScene && !waiting && bridge.current && <button className="primary" onClick={startSession}>
                Start Blender
              </button>}
            </>}
        </div>}
        {hasScene && !!objects.length && !showMessage && session.detail && <div className="detail">{session.detail}</div>}
      </section>
      {showPanel && <aside>
        <div className="objectTitle"><Layers/><h2>Layers</h2><span>{objects.length}</span>
          <IconButton title="Close layers" action={() => setSidebar(false)}><X/></IconButton>
        </div>
        {objects.length > 8 && <input type="search" placeholder="Find an object" aria-label="Find an object"
          value={filter} onChange={e => setFilter(e.target.value)}/>}
        <div className="list">
          {objects.filter(part => part.name.toLowerCase().includes(filter.trim().toLowerCase())).map(part =>
            <div key={part.id} className={'row' + (part.id === selected ? ' selected' : '') + (hidden.has(part.id) ? ' muted' : '')}>
              <button className="part" title={part.name} aria-pressed={part.id === selected} disabled={hidden.has(part.id)}
                onClick={() => select(selected === part.id ? '' : part.id)} onDoubleClick={() => view.current?.fit(part.id)}>
                <Box/><span dir="auto">{part.name}</span>
              </button>
              <IconButton title={(hidden.has(part.id) ? 'Show ' : 'Hide ') + part.name}
                action={() => toggle(part.id)}>{hidden.has(part.id) ? <EyeOff/> : <Eye/>}</IconButton>
            </div>)}
        </div>
      </aside>}
    </div>
  </main>;
}
createRoot(document.getElementById('root')!).render(<Workspace/>);
