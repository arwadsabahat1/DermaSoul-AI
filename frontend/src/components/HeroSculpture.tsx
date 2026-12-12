import { useEffect, useRef, useState, useSyncExternalStore } from "react";
import { useMotionPreference } from "../hooks/useMotionPreference";
import type * as Three from "three";

const enhancedArtwork = typeof window === "undefined" ? null
  : window.matchMedia("(min-width: 768px) and (pointer: fine)");
const subscribeToArtwork = (notify: () => void) => {
  enhancedArtwork?.addEventListener("change", notify);
  return () => enhancedArtwork?.removeEventListener("change", notify);
};

/** Decorative, lazy-loaded scene. Its lifecycle is independent of all app data. */
export function HeroSculpture({ paused }: { paused: boolean }) {
  const host = useRef<HTMLDivElement>(null);
  const reduced = useMotionPreference();
  const enhanced = useSyncExternalStore(subscribeToArtwork,
    () => enhancedArtwork?.matches ?? false, () => false);
  const pauseState = useRef(paused);
  pauseState.current = paused;
  const synchronizeAnimation = useRef<() => void>(() => {});
  const [ready, setReady] = useState(false);
  useEffect(() => {
    synchronizeAnimation.current();
  }, [paused]);
  useEffect(() => {
    const element = host.current;
    if (!element) return;
    const connection = (
      navigator as Navigator & { connection?: { saveData?: boolean } }
    ).connection;
    if (reduced || !enhanced || connection?.saveData) {
      setReady(false);
      return;
    }
    let disposed = false;
    const resources: (() => void)[] = [];
    let cleaned = false;
    const cleanScene = () => {
      if (cleaned) return;
      cleaned = true;
      for (const release of resources.reverse()) {
        try {
          release();
        } catch {
          /* Continue releasing the remaining graphics resources. */
        }
      }
    };
    const own = <Resource extends { dispose(): void }>(
      resource: Resource,
    ): Resource => {
      resources.push(() => resource.dispose());
      return resource;
    };
    let started = false;
    const initialize = async () => {
      if (started) return;
      started = true;
      try {
        const canvas = document.createElement("canvas");
        const context = canvas.getContext("webgl2", {
          alpha: true,
          antialias: true,
          powerPreference: "low-power",
          failIfMajorPerformanceCaveat: true,
        });
        if (!context) return;
        let rendererOwnsContext = false;
        resources.push(() => {
          if (!rendererOwnsContext) context.getExtension("WEBGL_lose_context")?.loseContext();
        });
        const T = await import("three");
        if (disposed) return;
        const renderer = new T.WebGLRenderer({
          canvas,
          context,
          alpha: true,
          antialias: true,
          powerPreference: "low-power",
        });
        resources.push(() => {
          renderer.dispose();
          renderer.forceContextLoss();
          canvas.remove();
        });
        rendererOwnsContext = true;
        renderer.setPixelRatio(Math.min(window.devicePixelRatio, 1.25));
        renderer.setClearColor(0x000000, 0);
        renderer.toneMapping = T.ACESFilmicToneMapping;
        renderer.toneMappingExposure = 1.35;
        const scene = new T.Scene();
        const camera = new T.PerspectiveCamera(37, 1, 0.1, 50);
        camera.position.set(0, 0, 6.9);
        // Glossy direct lighting preserves the sculpture without synchronous
        // environment-map generation or expensive transmission shader passes.
        const group = new T.Group();
        scene.add(group);
        class PetalCurve extends T.Curve<Three.Vector3> {
          constructor() {
            super();
          }
          getPoint(t: number, target = new T.Vector3()) {
            const u = t * Math.PI * 2,
              r = 1.12 + 0.22 * Math.cos(3 * u);
            return target.set(
              r * Math.cos(u),
              r * Math.sin(u),
              0.26 * Math.sin(3 * u),
            );
          }
        }
        const geometry = own(
          new T.TubeGeometry(new PetalCurve(), 128, 0.32, 20, true),
        );
        const material = own(
          new T.MeshPhongMaterial({
            color: "#75bfa0",
            specular: "#e4fff0",
            shininess: 100,
          }),
        );
        const main = new T.Mesh(geometry, material);
        main.rotation.set(0.35, 0.28, -0.5);
        group.add(main);
        const innerGeometry = own(new T.TorusGeometry(0.73, 0.095, 12, 96));
        const innerMaterial = own(
          new T.MeshPhongMaterial({
            color: "#e0dec1",
            specular: "#ffffff",
            shininess: 85,
          }),
        );
        const inner = new T.Mesh(innerGeometry, innerMaterial);
        inner.rotation.set(1.05, 0.35, -0.3);
        group.add(inner);
        const pearlGeometry = own(new T.SphereGeometry(0.24, 24, 16));
        const pearlMaterial = own(
          new T.MeshPhongMaterial({
            color: "#ecedcf",
            specular: "#ffffff",
            shininess: 90,
          }),
        );
        const pearl = new T.Mesh(pearlGeometry, pearlMaterial);
        pearl.position.set(0.08, 0.08, 0.3);
        group.add(pearl);
        const satellite = new T.Mesh(pearlGeometry, material);
        satellite.scale.setScalar(0.48);
        satellite.position.set(1.6, 0.85, -0.2);
        group.add(satellite);
        const orbitGeometry = own(new T.TorusGeometry(1.7, 0.008, 6, 128));
        const orbitMaterial = own(new T.MeshBasicMaterial({ color: "#d9e8b6" }));
        const orbit = new T.Mesh(orbitGeometry, orbitMaterial);
        orbit.rotation.set(1.1, 0.4, -0.3);
        group.add(orbit);
        scene.add(new T.AmbientLight(0xffffff, 1.4));
        const key = new T.DirectionalLight(0xffffff, 3.4);
        key.position.set(-3, 4, 5);
        scene.add(key);
        const fill = new T.DirectionalLight(0xdcebc2, 2);
        fill.position.set(3, -2, 1);
        scene.add(fill);
        // The fallback remains visible while the driver compiles shaders in parallel.
        await renderer.compileAsync(scene, camera);
        if (disposed || cleaned) return;
        element.appendChild(canvas);
        let frame = 0,
          lastFrame = 0,
          visible = true,
          contextLost = false;
        resources.push(() => cancelAnimationFrame(frame));
        let targetX = 0,
          targetY = 0;
        const render = () => {
          if (!contextLost && !disposed && !cleaned)
            renderer.render(scene, camera);
        };
        const resize = () => {
          const box = element.getBoundingClientRect();
          if (!box.width || !box.height) return;
          renderer.setSize(box.width, box.height, false);
          camera.aspect = box.width / box.height;
          camera.updateProjectionMatrix();
          render();
        };
        const observer = new ResizeObserver(resize);
        resources.push(() => observer.disconnect());
        observer.observe(element);
        resize();
        const canAnimate = () => !pauseState.current;
        const animate = (time: number) => {
          frame = 0;
          if (
            disposed ||
            cleaned ||
            contextLost ||
            !visible ||
            document.hidden ||
            !canAnimate()
          )
            return;
          if (time - lastFrame >= 32) {
            lastFrame = time;
            group.rotation.y += (targetX - group.rotation.y) * 0.045;
            group.rotation.x += (targetY - group.rotation.x) * 0.045;
            group.position.y = Math.sin(time * 0.0006) * 0.055;
            main.scale.set(1 + Math.sin(time * 0.00045) * 0.018, 1 + Math.cos(time * 0.0004) * 0.022, 1);
            main.rotation.z = -0.5 + Math.sin(time * 0.00035) * 0.03;
            inner.rotation.z = time * 0.00006;
            render();
          }
          frame = requestAnimationFrame(animate);
        };
        const schedule = () => {
          if (
            !frame &&
            !disposed &&
            !cleaned &&
            !contextLost &&
            canAnimate() &&
            visible &&
            !document.hidden
          )
            frame = requestAnimationFrame(animate);
        };
        const onVisibility = () => {
          if (document.hidden || !canAnimate()) {
            cancelAnimationFrame(frame);
            frame = 0;
          } else schedule();
        };
        synchronizeAnimation.current = onVisibility;
        const intersection = new IntersectionObserver((entries) => {
          visible = Boolean(entries[0]?.isIntersecting);
          if (!visible) {
            cancelAnimationFrame(frame);
            frame = 0;
          } else schedule();
        });
        resources.push(() => intersection.disconnect());
        intersection.observe(element);
        const parent = element.parentElement;
        const pointer = (event: PointerEvent) => {
          if (!canAnimate() || event.pointerType !== "mouse" || !parent) return;
          const box = parent.getBoundingClientRect();
          targetX = ((event.clientX - box.left) / box.width - 0.5) * 0.5;
          targetY = ((event.clientY - box.top) / box.height - 0.5) * 0.25;
        };
        const leave = () => {
          targetX = 0;
          targetY = 0;
        };
        parent?.addEventListener("pointermove", pointer);
        parent?.addEventListener("pointerleave", leave);
        resources.push(() => {
          parent?.removeEventListener("pointermove", pointer);
          parent?.removeEventListener("pointerleave", leave);
        });
        document.addEventListener("visibilitychange", onVisibility);
        resources.push(() =>
          document.removeEventListener("visibilitychange", onVisibility),
        );
        const lost = (event: Event) => {
          event.preventDefault();
          contextLost = true;
          cancelAnimationFrame(frame);
          frame = 0;
          setReady(false);
        };
        canvas.addEventListener("webglcontextlost", lost);
        resources.push(() =>
          canvas.removeEventListener("webglcontextlost", lost),
        );
        if (disposed) {
          cleanScene();
          return;
        }
        setReady(true);
        render();
        schedule();
      } catch {
        if (!disposed) setReady(false);
        cleanScene?.();
      }
    };
    const startObserver = new IntersectionObserver(
      (entries) => {
        if (entries.some((e) => e.isIntersecting)) {
          void initialize();
          startObserver.disconnect();
        }
      },
      { rootMargin: "100px" },
    );
    startObserver.observe(element);
    return () => {
      disposed = true;
      synchronizeAnimation.current = () => {};
      startObserver.disconnect();
      cleanScene?.();
      setReady(false);
    };
  }, [reduced, enhanced]);
  return (
    <div
      ref={host}
      className="ds-sculpture"
      data-ready={ready}
      aria-hidden="true"
    >
      <div className="ds-sculpture-fallback" />
    </div>
  );
}
