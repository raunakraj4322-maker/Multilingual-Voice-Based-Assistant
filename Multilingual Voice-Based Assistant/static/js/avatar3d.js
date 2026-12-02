/* Sharp 3D avatar — stylized Three.js character.
 * Lip-sync mouth, blinking, breathing, head gestures and arm waves.
 * Loads Three.js from CDN; if unavailable, app.js falls back to SVG avatar.
 * Global: window.SharpAvatar3D = { ready, attach(el), setPersona(key), setState(mode) }
 */
(function () {
  "use strict";

  const PERSONAS = {
    ava:  { skin: 0xf4cba4, hair: 0x4a2f5e, cloth: 0x7c6cff, accent: 0x4dd8ff, style: "bob",   glasses: false, bulk: 0.92 },
    rex:  { skin: 0xe8b98c, hair: 0x2e2118, cloth: 0xf59e0b, accent: 0xef4444, style: "short", glasses: false, bulk: 1.08 },
    mira: { skin: 0xc98d5f, hair: 0x191009, cloth: 0xf472b6, accent: 0xa78bfa, style: "long",  glasses: true,  bulk: 0.88 },
    kai:  { skin: 0x9c6b43, hair: 0x0f0f0f, cloth: 0x10b981, accent: 0x0ea5e9, style: "short", glasses: false, bulk: 1.0  },
  };

  const SharpAvatar3D = {
    ready: false,
    _scene: null, _camera: null, _renderer: null, _avatar: null,
    _parts: {}, _state: "idle", _persona: "ava", _mounted: false,
    _mouthOpen: 0, _blink: 0, _nextBlink: 2, _nextGesture: 0, _gestureT: -1,
    _raf: 0, _clock: null, _disposed: false,
  };
  window.SharpAvatar3D = SharpAvatar3D;

  function mat(color, rough = 0.7) {
    return new THREE.MeshStandardMaterial({ color, roughness: rough, metalness: 0.05 });
  }

  function buildAvatar(THREE, key) {
    const p = PERSONAS[key] || PERSONAS.ava;
    const g = new THREE.Group();
    const parts = {};

    // legs + shoes (full body, not a floating torso)
    const pantsMat = mat(0x232a3d, 0.8);
    for (const s of [-1, 1]) {
      const leg = new THREE.Mesh(new THREE.CapsuleGeometry(0.11, 0.3, 4, 12), pantsMat);
      leg.position.set(s * 0.17, 0.32, 0);
      g.add(leg);
      const shoe = new THREE.Mesh(new THREE.BoxGeometry(0.18, 0.09, 0.3), mat(0x14161f, 0.6));
      shoe.position.set(s * 0.17, 0.05, 0.04);
      g.add(shoe);
    }

    // torso — slimmer, shirt-like, ends at hips
    const torso = new THREE.Mesh(
      new THREE.CapsuleGeometry(0.36 * p.bulk, 0.4, 6, 18), mat(p.cloth, 0.55));
    torso.position.y = 0.82;
    g.add(torso);
    parts.torso = torso;

    // shoulders — gives the torso a human silhouette
    for (const s of [-1, 1]) {
      const sh = new THREE.Mesh(new THREE.SphereGeometry(0.16, 18, 14), mat(p.cloth, 0.55));
      sh.scale.set(1.15, 0.75, 0.95);
      sh.position.set(s * 0.33 * p.bulk, 1.22, 0);
      g.add(sh);
    }

    // accent collar
    const collar = new THREE.Mesh(
      new THREE.TorusGeometry(0.17, 0.045, 10, 24), mat(p.accent, 0.4));
    collar.rotation.x = Math.PI / 2;
    collar.position.y = 1.36;
    g.add(collar);

    // neck
    const neck = new THREE.Mesh(new THREE.CylinderGeometry(0.085, 0.11, 0.22, 12), mat(p.skin));
    neck.position.y = 1.5;
    g.add(neck);

    // head group (for nod/tilt gestures)
    const head = new THREE.Group();
    head.position.y = 1.72;
    g.add(head);
    parts.head = head;

    const skull = new THREE.Mesh(new THREE.SphereGeometry(0.44, 32, 24), mat(p.skin, 0.6));
    skull.scale.set(0.94, 1.06, 0.98);
    head.add(skull);
    parts.skull = skull;

    // nose
    const nose = new THREE.Mesh(new THREE.SphereGeometry(0.035, 10, 8), mat(p.skin, 0.6));
    nose.position.set(0, -0.03, 0.42);
    head.add(nose);

    // hair variants
    if (p.style === "short") {
      const hair = new THREE.Mesh(new THREE.SphereGeometry(0.455, 24, 16, 0, Math.PI * 2, 0, Math.PI * 0.55), mat(p.hair, 0.8));
      hair.position.y = 0.04; hair.scale.set(0.96, 1.0, 0.98);
      head.add(hair);
    } else if (p.style === "bob") {
      const cap = new THREE.Mesh(new THREE.SphereGeometry(0.465, 24, 16, 0, Math.PI * 2, 0, Math.PI * 0.6), mat(p.hair, 0.8));
      cap.position.y = 0.03; head.add(cap);
      for (const s of [-1, 1]) {
        const side = new THREE.Mesh(new THREE.SphereGeometry(0.15, 16, 12), mat(p.hair, 0.8));
        side.scale.set(0.65, 1.5, 0.75);
        side.position.set(s * 0.35, -0.03, 0.02);
        head.add(side);
      }
    } else { // long
      const cap = new THREE.Mesh(new THREE.SphereGeometry(0.465, 24, 16, 0, Math.PI * 2, 0, Math.PI * 0.55), mat(p.hair, 0.8));
      cap.position.y = 0.04; head.add(cap);
      const back = new THREE.Mesh(new THREE.BoxGeometry(0.46, 0.95, 0.2), mat(p.hair, 0.85));
      back.position.set(0, -0.38, -0.3);
      head.add(back);
    }

    // eyes — bigger, more forward-facing
    parts.eyes = [];
    for (const s of [-1, 1]) {
      const white = new THREE.Mesh(new THREE.SphereGeometry(0.085, 16, 12), mat(0xffffff, 0.3));
      white.position.set(s * 0.165, 0.06, 0.37);
      head.add(white);
      const pupil = new THREE.Mesh(new THREE.SphereGeometry(0.04, 12, 10), mat(0x1a1a2e, 0.3));
      pupil.position.set(s * 0.165, 0.06, 0.445);
      head.add(pupil);
      parts.eyes.push(white);
    }

    // brows
    for (const s of [-1, 1]) {
      const brow = new THREE.Mesh(new THREE.BoxGeometry(0.13, 0.025, 0.02), mat(p.hair, 0.9));
      brow.position.set(s * 0.165, 0.175, 0.415);
      brow.rotation.z = s * -0.15;
      head.add(brow);
    }

    // mouth — jaw that opens for lip-sync
    const mouth = new THREE.Mesh(new THREE.SphereGeometry(0.085, 16, 12), mat(0x8e2f3c, 0.5));
    mouth.scale.set(1.45, 0.22, 0.5);
    mouth.position.set(0, -0.16, 0.415);
    head.add(mouth);
    parts.mouth = mouth;
    const mouthInner = new THREE.Mesh(new THREE.SphereGeometry(0.065, 12, 10), mat(0x5e1f2a, 0.6));
    mouthInner.scale.set(1.3, 0.2, 0.4);
    mouthInner.position.set(0, -0.185, 0.425);
    head.add(mouthInner);
    parts.mouthInner = mouthInner;

    // glasses
    if (p.glasses) {
      const gm = mat(0x222222, 0.4);
      for (const s of [-1, 1]) {
        const ring = new THREE.Mesh(new THREE.TorusGeometry(0.115, 0.012, 8, 24), gm);
        ring.position.set(s * 0.165, 0.06, 0.425);
        head.add(ring);
      }
      const bridge = new THREE.Mesh(new THREE.BoxGeometry(0.09, 0.015, 0.015), gm);
      bridge.position.set(0, 0.06, 0.435);
      head.add(bridge);
    }

    // arms — pivot groups at shoulders for gestures, relaxed at sides
    parts.arms = [];
    for (const s of [-1, 1]) {
      const shoulder = new THREE.Group();
      shoulder.position.set(s * (0.42 * p.bulk), 1.2, 0);
      g.add(shoulder);
      const arm = new THREE.Mesh(new THREE.CapsuleGeometry(0.085, 0.42, 4, 12), mat(p.cloth, 0.6));
      arm.position.y = -0.3;
      shoulder.add(arm);
      const hand = new THREE.Mesh(new THREE.SphereGeometry(0.095, 14, 10), mat(p.skin, 0.6));
      hand.position.y = -0.56;
      shoulder.add(hand);
      shoulder.rotation.z = s * 0.32; // relaxed, slightly away from body
      parts.arms.push(shoulder);
    }

    // soft ground shadow disc
    const shadow = new THREE.Mesh(
      new THREE.CircleGeometry(0.7, 32),
      new THREE.MeshBasicMaterial({ color: 0x000000, transparent: true, opacity: 0.25 }));
    shadow.rotation.x = -Math.PI / 2;
    shadow.position.y = 0.005;
    g.add(shadow);

    parts.group = g;
    g.traverse(o => { if (o.isMesh) { o.castShadow = false; o.receiveShadow = false; } });
    return { group: g, parts };
  }

  function animate() {
    if (SharpAvatar3D._disposed || !SharpAvatar3D._scene) return;
    SharpAvatar3D._raf = requestAnimationFrame(animate);
    const t = SharpAvatar3D._clock.getElapsedTime();
    const P = SharpAvatar3D._parts, st = SharpAvatar3D._state;
    const speaking = st === "speaking";

    // breathing (always)
    const br = Math.sin(t * 1.6) * 0.012;
    if (P.torso) P.torso.scale.set(1 + br, 1 + br * 1.6, 1 + br);

    // blink
    SharpAvatar3D._nextBlink -= 1 / 60;
    if (SharpAvatar3D._nextBlink <= 0) { SharpAvatar3D._blink = 0.14; SharpAvatar3D._nextBlink = 2 + Math.random() * 3; }
    if (SharpAvatar3D._blink > 0) {
      SharpAvatar3D._blink -= 1 / 60;
      const k = Math.max(0.08, Math.abs(Math.sin(SharpAvatar3D._blink * 40)));
      for (const e of P.eyes || []) e.scale.y = k;
    } else for (const e of P.eyes || []) e.scale.y = 1;

    // mouth lip-sync — syllable-rate oscillation while speaking
    let target = 0;
    if (speaking) {
      const syll = Math.sin(t * 11) * 0.5 + Math.sin(t * 23 + 1.3) * 0.35 + Math.sin(t * 5.7) * 0.4;
      target = 0.25 + Math.abs(syll) * 0.75;
      // head nods with phrases
      P.head.rotation.x = Math.sin(t * 2.2) * 0.05 + Math.sin(t * 5.1) * 0.03;
      P.head.rotation.z = Math.sin(t * 1.4) * 0.03;
    } else if (st === "thinking") {
      P.head.rotation.x = -0.12 + Math.sin(t * 1.8) * 0.03; // looks up, pondering
      P.head.rotation.z = 0.08;
    } else if (st === "listening") {
      P.head.rotation.x = 0.08;                            // leans in
      P.head.rotation.z = Math.sin(t * 1.1) * 0.02;
      P.group.position.y = Math.sin(t * 1.3) * 0.01;
    } else {
      P.head.rotation.x *= 0.9; P.head.rotation.z *= 0.9;
      P.group.position.y *= 0.9;
    }
    SharpAvatar3D._mouthOpen += (target - SharpAvatar3D._mouthOpen) * 0.35;
    const mo = SharpAvatar3D._mouthOpen;
    if (P.mouth) { P.mouth.scale.y = 0.25 + mo * 1.5; P.mouth.scale.x = 1.4 - mo * 0.3; }
    if (P.mouthInner) { P.mouthInner.scale.y = 0.2 + mo * 1.3; }

    // body gesture — periodic arm wave while speaking
    if (speaking) {
      SharpAvatar3D._nextGesture -= 1 / 60;
      if (SharpAvatar3D._nextGesture <= 0) { SharpAvatar3D._gestureT = 0; SharpAvatar3D._nextGesture = 2 + Math.random() * 2.5; }
    }
    const R = P.arms && P.arms[1];
    if (R) {
      if (SharpAvatar3D._gestureT >= 0 && SharpAvatar3D._gestureT < 1) {
        SharpAvatar3D._gestureT += 1 / 60 / 0.9;
        const k = Math.sin(Math.min(SharpAvatar3D._gestureT, 1) * Math.PI);
        R.rotation.z = -0.18 - k * 1.5;          // right arm raises & waves
        R.rotation.x = Math.sin(SharpAvatar3D._gestureT * Math.PI * 3) * 0.4 * k;
        if (SharpAvatar3D._gestureT >= 1) { SharpAvatar3D._gestureT = -1; R.rotation.set(0.18 * -1, 0, -0.18 * -1); }
      } else {
        R.rotation.z += ((-0.18) - R.rotation.z) * 0.08;
        R.rotation.x *= 0.9;
      }
      if (P.arms[0]) P.arms[0].rotation.z += (0.18 - P.arms[0].rotation.z) * 0.08;
    }

    // subtle whole-body sway
    if (P.group) {
      P.group.rotation.y = Math.sin(t * 0.5) * 0.06;
      P.group.position.x = Math.sin(t * 0.4) * 0.01;
    }

    SharpAvatar3D._renderer.render(SharpAvatar3D._scene, SharpAvatar3D._camera);
  }

  function teardown() {
    if (SharpAvatar3D._raf) cancelAnimationFrame(SharpAvatar3D._raf);
    if (SharpAvatar3D._renderer) {
      SharpAvatar3D._renderer.dispose();
      if (SharpAvatar3D._renderer.domElement.parentNode)
        SharpAvatar3D._renderer.domElement.parentNode.removeChild(SharpAvatar3D._renderer.domElement);
    }
    SharpAvatar3D._scene = null; SharpAvatar3D._avatar = null; SharpAvatar3D._parts = {};
    SharpAvatar3D._mounted = false; SharpAvatar3D.ready = false;
  }

  SharpAvatar3D.attach = function (container) {
    if (typeof THREE === "undefined") return false;
    if (SharpAvatar3D._mounted && SharpAvatar3D._renderer && SharpAvatar3D._renderer.domElement.parentNode === container)
      return true;
    teardown();
    try {
      const w = container.clientWidth || 160, h = container.clientHeight || 160;
      const scene = new THREE.Scene();
      const camera = new THREE.PerspectiveCamera(38, w / h, 0.1, 20);
      camera.position.set(0, 1.5, 3.4);
      camera.lookAt(0, 1.35, 0);

      scene.add(new THREE.HemisphereLight(0xffffff, 0x334466, 1.0));
      const key = new THREE.DirectionalLight(0xffffff, 1.4);
      key.position.set(1.5, 3, 2.5);
      scene.add(key);
      const rim = new THREE.DirectionalLight(0x7c6cff, 0.7);
      rim.position.set(-2, 2, -1.5);
      scene.add(rim);

      const built = buildAvatar(THREE, SharpAvatar3D._persona);
      scene.add(built.group);

      const renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true });
      renderer.setSize(w, h);
      renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
      container.appendChild(renderer.domElement);
      renderer.domElement.style.cssText = "position:absolute;inset:0;width:100%;height:100%;display:block;";

      SharpAvatar3D._scene = scene; SharpAvatar3D._camera = camera;
      SharpAvatar3D._renderer = renderer; SharpAvatar3D._avatar = built.group;
      SharpAvatar3D._parts = built.parts;
      SharpAvatar3D._clock = new THREE.Clock();
      SharpAvatar3D._mounted = true; SharpAvatar3D.ready = true;
      SharpAvatar3D._disposed = false;
      animate();
      return true;
    } catch (e) {
      console.warn("3D avatar failed, using SVG fallback:", e);
      teardown();
      return false;
    }
  };

  SharpAvatar3D.setPersona = function (key) {
    SharpAvatar3D._persona = key;
    // rebuild in place if mounted — cheap enough at this scale
    const container = SharpAvatar3D._renderer && SharpAvatar3D._renderer.domElement.parentNode;
    if (container) {
      teardown();
      SharpAvatar3D.attach(container);
    }
  };

  SharpAvatar3D.setState = function (mode) {
    SharpAvatar3D._state = mode || "idle";
    if (mode !== "speaking") { SharpAvatar3D._nextGesture = 0; SharpAvatar3D._gestureT = -1; }
  };

  /* boot: wait for THREE (loaded via importmap before this module) */
  function boot() {
    if (typeof THREE === "undefined") return; // stay on SVG fallback
    // expose a hook app.js can call once DOM is ready
    window.__sharpAvatar3D = SharpAvatar3D;
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", boot);
  else boot();
})();
