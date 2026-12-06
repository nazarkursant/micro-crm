import {
  AmbientLight, Color, DirectionalLight, Mesh, MeshStandardMaterial, PerspectiveCamera,
  Scene, Sphere, Vector3, WebGLRenderer,
} from "three";
import { OrbitControls } from "./vendor/OrbitControls.js";
import { STLLoader } from "./vendor/STLLoader.js";

const loader = new STLLoader();

async function studio(url) {
  const geometry = await loader.loadAsync(url);
  const bounds = new Sphere();
  geometry.computeBoundingSphere();
  bounds.copy(geometry.boundingSphere);
  if (!Number.isFinite(bounds.radius) || bounds.radius <= 0) {
    geometry.dispose();
    throw new Error("This model has no visible geometry.");
  }
  geometry.translate(-bounds.center.x, -bounds.center.y, -bounds.center.z);
  geometry.scale(1 / bounds.radius, 1 / bounds.radius, 1 / bounds.radius);
  geometry.rotateX(-Math.PI / 2);

  const scene = new Scene();
  const material = new MeshStandardMaterial({ color: new Color("#c49937"), roughness: 0.63 });
  scene.add(new Mesh(geometry, material));
  scene.add(new AmbientLight("#fff7e5", 1.3));
  const key = new DirectionalLight("#fff3dc", 2.9);
  key.position.set(-3, 5, 6);
  scene.add(key);
  const fill = new DirectionalLight("#cbe4f6", 2);
  fill.position.set(4, 1, -5);
  scene.add(fill);

  const camera = new PerspectiveCamera(35, 1, 0.02, 100);
  const target = new Vector3(0, 0, 0);
  camera.position.set(2.4, 1.65, 2.8);
  camera.lookAt(target);
  return { scene, camera, dispose: () => { geometry.dispose(); material.dispose(); } };
}

export async function attachViewer(stage, url) {
  const model = await studio(url);
  let renderer;
  try {
    renderer = new WebGLRenderer({ antialias: true, alpha: true });
  } catch (error) {
    model.dispose();
    throw error;
  }

  const { camera, scene } = model;
  renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
  renderer.domElement.setAttribute("aria-label", "Interactive STL preview");
  stage.replaceChildren(renderer.domElement);
  const controls = new OrbitControls(camera, renderer.domElement);
  controls.minDistance = 0.4;
  controls.maxDistance = 30;
  const render = () => renderer.render(scene, camera);
  controls.addEventListener("change", render);
  const resize = () => {
    const { clientWidth: width, clientHeight: height } = stage;
    if (!width || !height) return;
    camera.aspect = width / height;
    camera.updateProjectionMatrix();
    renderer.setSize(width, height, false);
    render();
  };
  const observer = new ResizeObserver(resize);
  observer.observe(stage);
  resize();

  return {
    reset: () => controls.reset(),
    dispose: () => {
      observer.disconnect();
      controls.dispose();
      model.dispose();
      renderer.dispose();
      renderer.forceContextLoss();
    },
  };
}

let thumbnailRenderer;
let thumbnailQueue = Promise.resolve();
const thumbnailCache = new Map();

export function thumbnail(url) {
  if (thumbnailCache.has(url)) return thumbnailCache.get(url);
  const next = thumbnailQueue.then(async () => {
    thumbnailRenderer ??= new WebGLRenderer({ antialias: true, alpha: true });
    const model = await studio(url);
    try {
      thumbnailRenderer.setSize(380, 304);
      model.camera.aspect = 380 / 304;
      model.camera.updateProjectionMatrix();
      thumbnailRenderer.render(model.scene, model.camera);
      return thumbnailRenderer.domElement.toDataURL("image/png");
    } finally {
      model.dispose();
    }
  });
  thumbnailQueue = next.catch(() => {});
  thumbnailCache.set(url, next);
  if (thumbnailCache.size > 100) thumbnailCache.delete(thumbnailCache.keys().next().value);
  return next;
}
