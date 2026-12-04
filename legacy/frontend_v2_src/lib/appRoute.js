// 应用级小工具：前端路由（/projects/<id>/step/<n>）、随机种子、本地缓存读取
import { CUSTOM_CHIPS_KEY } from '../data/presets';

export const HEALTH_CACHE_KEY = 'comfy_studio_last_health_v1';

export function randomSeed() {
  return Math.floor(Math.random() * 2147483647) + 1;
}

export function parseAppRoute(pathname) {
  const clean = (pathname || '/').replace(/\/+$/, '') || '/';
  if (clean === '/') return { view: 'home', projectId: null, step: 1 };
  const m = /^\/projects\/([^/]+)(?:\/step\/([123]))?$/.exec(clean);
  if (m) {
    return {
      view: 'studio',
      projectId: decodeURIComponent(m[1]),
      step: m[2] ? Number(m[2]) : null,
    };
  }
  return { view: 'home', projectId: null, step: 1 };
}

export function buildStudioPath(pid, step = 1) {
  const safeStep = [1, 2, 3].includes(Number(step)) ? Number(step) : 1;
  if (!pid) return '/';
  return `/projects/${encodeURIComponent(pid)}/step/${safeStep}`;
}

export function pushBrowserPath(path, replace = false) {
  if (typeof window === 'undefined') return;
  if (window.location.pathname === path) return;
  if (replace) {
    window.history.replaceState(null, '', path);
  } else {
    window.history.pushState(null, '', path);
  }
}

export function loadCustomChips() {
  try {
    const arr = JSON.parse(localStorage.getItem(CUSTOM_CHIPS_KEY) || '[]');
    return Array.isArray(arr) ? arr : [];
  } catch {
    return [];
  }
}
