import { Color, Matrix4, OrthographicCamera, Vector3 } from 'three';
import type { Shape } from './viewport';

// A sandboxed webview may deny WebGL or lose its graphics process mid-session.
// Keep the same Three camera, object visibility and picking in that case.
export function drawSoftware(canvas: HTMLCanvasElement, parts: Map<string, Shape>,
                             camera: OrthographicCamera, grid: boolean) {
  const ctx = canvas.getContext('2d')!;
  const {width, height} = canvas;
  camera.updateMatrixWorld();
  const projection = new Matrix4().multiplyMatrices(camera.projectionMatrix, camera.matrixWorldInverse);
  const image = ctx.createImageData(width, height);
  const pixels = new Uint32Array(image.data.buffer);
  const depth = new Float32Array(pixels.length).fill(Infinity);
  const v = new Vector3();
  const a = new Vector3(), b = new Vector3(), c = new Vector3();
  const light = new Vector3(-2, -3, 5).normalize();
  for (const part of parts.values()) {
    if (!part.visible) continue;
    const attr = part.geometry.getAttribute('position');
    const indices = part.geometry.index?.array;
    const projected = new Float32Array(attr.count * 3);
    const rgb = new Color().copy(part.material.color).convertLinearToSRGB();
    const pixel = (shade: number) => 0xff000000 | (rgb.b * shade << 16) | (rgb.g * shade << 8) | (rgb.r * shade | 0);
    for (let n = 0; n < attr.count; n++) {
      v.fromBufferAttribute(attr, n).applyMatrix4(projection);
      const x = (v.x + 1) * width / 2, y = (1 - v.y) * height / 2;
      projected.set([x, y, v.z], n * 3);
      if (!indices && x >= 0 && x < width && y >= 0 && y < height) {
        const i = Math.floor(y) * width + Math.floor(x);
        if (v.z < depth[i]) { depth[i] = v.z; pixels[i] = pixel(255); }
      }
    }
    if (!indices) continue;
    for (let n = 0; n < indices.length; n += 3) {
      const i = indices[n] * 3, j = indices[n + 1] * 3, k = indices[n + 2] * 3;
      const x = projected[i], y = projected[i+1], z = projected[i+2];
      const dx = projected[j] - x, dy = projected[j+1] - y;
      const ex = projected[k] - x, ey = projected[k+1] - y;
      const area = dx * ey - dy * ex;
      if (Math.abs(area) < 1e-8) continue;
      const minX = Math.max(0, Math.floor(Math.min(x, x+dx, x+ex)));
      const maxX = Math.min(width-1, Math.ceil(Math.max(x, x+dx, x+ex)));
      const minY = Math.max(0, Math.floor(Math.min(y, y+dy, y+ey)));
      const maxY = Math.min(height-1, Math.ceil(Math.max(y, y+dy, y+ey)));
      a.fromBufferAttribute(attr, indices[n]);
      b.fromBufferAttribute(attr, indices[n+1]).sub(a);
      c.fromBufferAttribute(attr, indices[n+2]).sub(a);
      const norm = b.cross(c).normalize();
      const color = pixel(150 + 105 * Math.max(0, norm.dot(light)));
      for (let py = minY; py <= maxY; py++) {
        for (let px = minX; px <= maxX; px++) {
          const u = ((px+.5-x) * ey - (py+.5-y) * ex) / area;
          const w = (dx * (py+.5-y) - dy * (px+.5-x)) / area;
          if (u < 0 || w < 0 || u+w > 1) continue;
          const distance = z + u * (projected[j+2] - z) + w * (projected[k+2] - z);
          const offset = py * width + px;
          if (distance < depth[offset]) {
            depth[offset] = distance;
            pixels[offset] = color;
          }
        }
      }
    }
  }
  ctx.putImageData(image, 0, 0);
  if (grid) {
    ctx.globalCompositeOperation = 'destination-over';
    ctx.strokeStyle = '#8c98a326';
    ctx.beginPath();
    for (let x = .5; x < width; x += 32) { ctx.moveTo(x, 0); ctx.lineTo(x, height); }
    for (let y = .5; y < height; y += 32) { ctx.moveTo(0, y); ctx.lineTo(width, y); }
    ctx.stroke();
    ctx.globalCompositeOperation = 'source-over';
  }
}
