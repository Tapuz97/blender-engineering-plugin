import {
  Box3, BufferAttribute, BufferGeometry, Color, DirectionalLight, DoubleSide, GridHelper,
  HemisphereLight, Mesh, MeshStandardMaterial, OrthographicCamera, Points, PointsMaterial,
  Raycaster, Scene, Vector2, Vector3, WebGLRenderer
} from 'three';
import { OrbitControls } from 'three/examples/jsm/controls/OrbitControls.js';
import type { Part } from './bridge';
import { drawSoftware } from './software';

export type Shape = Mesh<BufferGeometry, MeshStandardMaterial> | Points<BufferGeometry, PointsMaterial>;

function decode(text: string) {
  const raw = atob(text);
  const bytes = new Uint8Array(raw.length);
  for (let i = 0; i < raw.length; i++) bytes[i] = raw.charCodeAt(i);
  return bytes.buffer;
}

function mesh(part: Part): Shape {
  const geometry = new BufferGeometry();
  const positions = new Float32Array(decode(part.positions));
  if (!positions.length || positions.length % 3) throw new Error('Invalid vertex data for ' + part.name);
  geometry.setAttribute('position', new BufferAttribute(positions, 3));
  const color = new Color(part.color || '#9cabb8');
  if (part.indices) {
    const indices = new Uint32Array(decode(part.indices));
    if (indices.length % 3 || indices.some(i => i >= positions.length / 3)) {
      throw new Error('Invalid triangles for ' + part.name);
    }
    geometry.setIndex(new BufferAttribute(indices, 1));
    return new Mesh(geometry, new MeshStandardMaterial({color, roughness: 0.68,
      flatShading: true, side: DoubleSide}));
  }
  return new Points(geometry, new PointsMaterial({color, size: 2, sizeAttenuation: false}));
}

function dispose(shape: Shape | GridHelper) {
  shape.geometry.dispose();
  shape.material.dispose();
}

export function createViewport(canvas: HTMLCanvasElement, compass: HTMLCanvasElement, pick: (id: string) => void) {
  const context = canvas.getContext('webgl2', {alpha: true, antialias: true});
  const renderer = context && new WebGLRenderer({canvas, context, alpha: true, antialias: true});
  renderer?.setPixelRatio(Math.min(devicePixelRatio, 2));
  const software = document.createElement('canvas');
  software.className = 'software';
  software.style.pointerEvents = 'none';
  software.hidden = true;
  canvas.after(software);
  const scene = new Scene();
  const camera = new OrthographicCamera(-1, 1, 1, -1, 0.001, 100);
  camera.up.set(0, 0, 1);
  camera.position.set(1.35, -1.75, 1.3);
  const orbit = new OrbitControls(camera, canvas);
  orbit.zoomToCursor = true;
  orbit.minZoom = 0.02;
  orbit.maxZoom = 1000;
  const parts = new Map<string, Shape>();
  const key = new DirectionalLight(0xffffff, 2.1);
  key.position.set(-2, -3, 5);
  const rim = new DirectionalLight(0xf2f8ff, 1.7);
  rim.position.set(2, 3, 2);
  const fill = new HemisphereLight(0xffffff, 0x9eabc2, 1.4);
  fill.position.set(0, 0, 1);
  scene.add(key, rim, fill);
  let grid: GridHelper | undefined;
  let gridEnabled = true;
  let span = 1;
  let aspect = 1;
  let frame = 0;
  let visibleModel = '';
  const axes = [
    {label: 'X', color: '#ca4b57', vector: new Vector3(1, 0, 0)},
    {label: 'Y', color: '#558d34', vector: new Vector3(0, 1, 0)},
    {label: 'Z', color: '#337ec7', vector: new Vector3(0, 0, 1)}
  ];
  const pen = compass.getContext('2d')!;
  const buttons = compass.parentElement!.querySelectorAll('button');
  function drawCompass() {
    pen.setTransform(2, 0, 0, 2, 70, 70);
    pen.clearRect(-35, -35, 70, 70);
    const q = camera.quaternion.clone().invert();
    const projected = axes.map((axis, i) => ({...axis, button: buttons[i], d: axis.vector.clone().applyQuaternion(q)}));
    const used: Vector2[] = [];
    for (const {d, color, button} of projected.sort((a, b) => b.d.z - a.d.z)) {
      const point = new Vector2(d.x * 25, -d.y * 25);
      // Keep both handles clickable when two projected axes line up.
      for (const other of used) {
        if (point.distanceTo(other) < 18) {
          const delta = point.clone().sub(other);
          if (!delta.lengthSq()) delta.set(-other.y, other.x);
          point.copy(other).addScaledVector(delta.normalize(), 18);
        }
      }
      used.push(point);
      pen.strokeStyle = color;
      pen.lineWidth = 1.5;
      pen.beginPath();
      pen.moveTo(-d.x * 15, d.y * 15);
      pen.lineTo(point.x, point.y);
      pen.stroke();
      button.style.transform = 'translate(' + point.x + 'px,' + point.y + 'px)';
      button.style.backgroundColor = color;
    }
  }
  function render() {
    if (frame) return;
    frame = requestAnimationFrame(() => {
      frame = 0;
      const gpu = !!renderer && !context?.isContextLost();
      software.hidden = gpu;
      if (gpu) renderer.render(scene, camera);
      else drawSoftware(software, parts, camera, gridEnabled);
      drawCompass();
    });
  }
  orbit.addEventListener('change', render);
  canvas.addEventListener('webglcontextlost', render);
  canvas.addEventListener('webglcontextrestored', render);
  function updateProjection() {
    const h = span / Math.min(1, aspect);
    camera.top = h / 2;
    camera.bottom = -camera.top;
    camera.right = camera.top * aspect;
    camera.left = -camera.right;
    camera.updateProjectionMatrix();
    render();
  }
  const resize = new ResizeObserver(([entry]) => {
    const {width, height} = entry.contentRect;
    if (!width || !height) return;
    aspect = width / height;
    renderer?.setSize(width, height, false);
    software.width = Math.max(1, width);
    software.height = Math.max(1, height);
    updateProjection();
  });
  resize.observe(canvas);
  function fit(id?: string, reset = false) {
    const box = new Box3();
    for (const [key, shape] of parts) {
      if (shape.visible && (!id || id === key)) box.expandByObject(shape);
    }
    if (box.isEmpty()) return;
    const direction = reset ? new Vector3(1.35, -1.75, 1.3) : camera.position.clone().sub(orbit.target);
    const center = box.getCenter(new Vector3());
    span = Math.max(1e-7, box.getSize(new Vector3()).length() * 1.12);
    camera.position.copy(center).addScaledVector(direction.normalize(), span * 3);
    camera.near = span / 10000;
    camera.far = span * 100;
    camera.zoom = 1;
    orbit.target.copy(center);
    orbit.update();
    updateProjection();
  }
  let down = new Vector2();
  function pointerDown(e: PointerEvent) { down.set(e.clientX, e.clientY); }
  function pointerUp(e: PointerEvent) {
    const point = new Vector2(e.clientX, e.clientY);
    if (e.button !== 0 || point.distanceTo(down) > 4) return;
    const rect = canvas.getBoundingClientRect();
    const ray = new Raycaster();
    ray.params.Points.threshold = span / (camera.zoom * rect.height) * 4;
    ray.setFromCamera(new Vector2((point.x - rect.left) / rect.width * 2 - 1,
      1 - (point.y - rect.top) / rect.height * 2), camera);
    const first = ray.intersectObjects([...parts.values()].filter(p => p.visible), false)[0];
    pick(first?.object.name ?? '');
  }
  canvas.addEventListener('pointerdown', pointerDown);
  canvas.addEventListener('pointerup', pointerUp);
  function clear() {
    for (const shape of parts.values()) {
      scene.remove(shape);
      dispose(shape);
    }
    parts.clear();
    if (grid) {
      scene.remove(grid);
      dispose(grid);
      grid = undefined;
    }
  }
  return {
    update(objects: Part[], model: string) {
      const reset = !parts.size || model !== visibleModel;
      visibleModel = model;
      clear();
      const box = new Box3();
      for (const part of objects) {
        const shape = mesh(part);
        shape.name = part.id;
        shape.userData.color = shape.material.color.clone();
        parts.set(part.id, shape);
        scene.add(shape);
        box.expandByObject(shape);
      }
      if (!box.isEmpty()) {
        const center = box.getCenter(new Vector3());
        const size = Math.max(box.getSize(new Vector3()).length(), 1e-7);
        grid = new GridHelper(size * 2.4, 24, 0x758393, 0x8997a6);
        grid.material.transparent = true;
        grid.material.opacity = .23;
        grid.rotation.x = Math.PI / 2;
        grid.position.set(center.x, center.y, box.min.z - size * .002);
        grid.visible = gridEnabled;
        scene.add(grid);
        if (reset || center.distanceTo(orbit.target) > span * 2 || size > span * 3 || size < span / 5) fit('', reset);
      }
      render();
    },
    display(selected: string, hidden: Set<string>) {
      for (const [id, shape] of parts) {
        shape.visible = !hidden.has(id);
        shape.material.color.copy(shape.userData.color);
        if (selected === id) shape.material.color.set('#ff8c3b');
      }
      render();
    },
    setGrid(value: boolean) {
      gridEnabled = value;
      if (grid) grid.visible = value;
      render();
    },
    fit,
    orient(index: number) {
      const direction = camera.position.clone().sub(orbit.target);
      const distance = direction.length();
      const axis = axes[index].vector.clone();
      if (direction.normalize().dot(axis) > .99999) axis.negate();
      // OrbitControls uses Z up. Keep a tiny offset at either pole so Y
      // consistently points up when looking down onto the XY plane.
      if (index === 2) axis.y = -1e-6;
      camera.position.copy(orbit.target).addScaledVector(axis.normalize(), distance);
      orbit.update();
      render();
    },
    zoom(factor: number) {
      camera.zoom = Math.max(orbit.minZoom, Math.min(orbit.maxZoom, camera.zoom * factor));
      updateProjection();
    },
    dispose() {
      cancelAnimationFrame(frame);
      resize.disconnect();
      canvas.removeEventListener('pointerdown', pointerDown);
      canvas.removeEventListener('pointerup', pointerUp);
      orbit.dispose();
      clear();
      canvas.removeEventListener('webglcontextlost', render);
      canvas.removeEventListener('webglcontextrestored', render);
      software.remove();
      renderer?.dispose();
    }
  };
}
