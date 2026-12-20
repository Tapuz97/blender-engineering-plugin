import { useEffect, useRef, useState, type ReactNode } from 'react';
import { createRoot } from 'react-dom/client';
import { Box, Boxes, Eye, EyeOff, Grid2x2, Maximize, Minus, PanelRight, Plus, RotateCcw, X } from 'lucide-react';
import { connect, type Bridge, type Mode, type Snapshot } from './bridge';
import { createViewport } from './viewport';

function IconButton({title, children, action, pressed}: {
  title: string; children: ReactNode; action: () => void; pressed?: boolean;
}) {
  return <button title={title} aria-label={title} aria-pressed={pressed} onClick={action}>{children}</button>;
}
function message(error: unknown) {
  return error instanceof Error ? error.message : 'The session could not be reached.';
}

function Workspace() {
  const surface = useRef<HTMLCanvasElement>(null);
  const compass = useRef<HTMLCanvasElement>(null);
  const view = useRef<ReturnType<typeof createViewport>>(null);
  const bridge = useRef<Bridge>(null);
  const revision = useRef('');
  const epoch = useRef(0);
  const [session, setSession] = useState<Snapshot>({status:'starting',mode:'headless'});
  const [loading, setLoading] = useState<Mode>();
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
        const next = await bridge.current.state(revision.current);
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
    connect(stop).then(client => {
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

  async function switchMode(mode: Mode) {
    if (!bridge.current || loadingRef.current) return;
    loadingRef.current = true;
    epoch.current++;
    setLoading(mode);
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
      setLoading(undefined);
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
  const showPanel = sidebar && hasScene;
  const waiting = !!loading || session.status === 'starting';
  const active = loading || session.mode;
  const visible = objects.length - hidden.size;
  const title = session.scene || 'Blender Engineering';
  const hint = modeError || error || graphicsError || (waiting ? 'Connecting to Blender…' :
    session.detail || (!hasScene ? 'Blender is offline' : 'No visible geometry'));
  const showMessage = !!(error || modeError || graphicsError || !hasScene || !objects.length || !visible);
  return <main>
    <header>
      <img width="29" height="29" src={document.querySelector<HTMLLinkElement>('link[rel=icon]')!.href} alt="" />
      <h1 title={session.file || title} dir="auto">{title}</h1>
      <div className="modes" role="group" aria-label="Blender mode">
        {(['headless','interactive'] as const).map(mode =>
          <button key={mode} disabled={!!loading || !bridge.current}
            title={mode === 'headless' && active === 'interactive'
              ? 'Resume separate headless session. Edits in Blender stay in its window.' : undefined}
            aria-pressed={active === mode} onClick={() => switchMode(mode)}>
            {mode === 'headless' ? 'Headless' : 'Interactive'}
          </button>)}
      </div>
      {hasScene && <IconButton title="Objects" pressed={showPanel} action={() => setSidebar(!sidebar)}><PanelRight/></IconButton>}
    </header>
    <div className="content">
      <section className="stage" aria-label="Model viewport">
        <canvas className="model" ref={surface} aria-label="3D model" tabIndex={0}
          onKeyDown={e => {
            if (e.key === 'Escape') select('');
            if (e.key.toLowerCase() === 'f') view.current?.fit(selected);
          }}
          onDoubleClick={() => view.current?.fit(selected)}/>
        <canvas ref={compass} className="compass" width="140" height="140" hidden={!objects.length || !!graphicsError} aria-hidden="true"/>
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
              !hasScene && !waiting && bridge.current && <button className="primary" onClick={() => switchMode(active)}>
                {active === 'interactive' ? 'Open Blender' : 'Start headless'}
              </button>}
            </>}
        </div>}
        {hasScene && !!objects.length && !showMessage && session.detail && <div className="detail">{session.detail}</div>}
      </section>
      {showPanel && <aside>
        <div className="objectTitle"><Boxes/><h2>Objects</h2><span>{objects.length}</span>
          <IconButton title="Close object list" action={() => setSidebar(false)}><X/></IconButton>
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
