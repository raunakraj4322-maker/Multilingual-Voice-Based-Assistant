/* Sharp 3D avatar — stylized Three.js human character.
 * Lip-sync mouth, blinking, breathing, weight-shift idle, lean-in listening,
 * thinking pose (hand to chin), and alternating speech gestures.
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
    _mouthOpen: 0, _blink: 0, _nextBlink: 2, _nextGesture: 0, _gestureT: -1, _gestureArm: 0,
    _raf: 0, _clock: null, _disposed: false, _ro: null,
  };
  window.SharpAvatar3D = SharpAvatar3D;

  function mat(color, rough = 0.7) {
    return new THREE.MeshStandardMaterial({ color, roughness: rough, metalness: 0.05 });
  }

  /* Human-proportioned body: lathe torso (hips→waist→chest→shoulders),
   * long legs, arms that hang naturally with a slight forward bend. */
  function buildAvatar(THREE, key) {
    const p = PERSONAS[key] || PERSONAS.ava;
    const g = new THREE.Group();
    const parts = {};
    const b = p.bulk;

    // ---- legs + shoes ----
    const pantsMat = mat(0x2a3350, 0.85);
    for (const s of [-1, 1]) {
      const leg = new THREE.Mesh(new THREE.CapsuleGeometry(0.095, 0.4, 4, 12), pantsMat);
      leg.position.set(s * 0.15 * b, 0.36, 0);
      g.add(leg);
      const shoe = new THREE.Mesh(new THREE.BoxGeometry(0.17, 0.09, 0.32), mat(0x171a26, 0.55));
      shoe.position.set(s * 0.15 * b, 0.05, 0.05);
      g.add(shoe);
    }

    // ---- pelvis / hips ----
    const pelvis = new THREE.Mesh(new THREE.SphereGeometry(0.3, 20, 14), pantsMat);
    pelvis.scale.set(1.15 * b, 0.62, 0.9);
    pelvis.position.y = 0.68;
    g.add(pelvis);

    // ---- torso: lathe profile for a natural human taper ----
    // geometry is centered on y=0 (offset -1.04) so breathing scale stays symmetric
    const profile = [
      new THREE.Vector2(0.001, -0.42),
      new THREE.Vector2(0.27, -0.40),   // hips
      new THREE.Vector2(0.285, -0.26),  // waist
      new THREE.Vector2(0.32, -0.04),   // lower chest
      new THREE.Vector2(0.345, 0.12),   // chest
      new THREE.Vector2(0.30, 0.26),    // upper chest → shoulders
      new THREE.Vector2(0.16, 0.36),    // trapezius → neck base
      new THREE.Vector2(0.13, 0.42),
    ];
    const torsoGeo = new THREE.LatheGeometry(profile, 28);
    const torso = new THREE.Mesh(torsoGeo, mat(p.cloth, 0.6));
    torso.position.y = 1.04;
    g.add(torso);
    parts.torso = torso;

    // ---- shoulders (deltoids) ----
    for (const s of [-1, 1]) {
      const sh = new THREE.Mesh(new THREE.SphereGeometry(0.15, 18, 14), mat(p.cloth, 0.6));
      sh.scale.set(1.2, 0.7, 0.95);
      sh.position.set(s * 0.37 * b, 1.28, 0);
      g.add(sh);
    }

    // accent collar
    const collar = new THREE.Mesh(
      new THREE.TorusGeometry(0.16, 0.04, 10, 24), mat(p.accent, 0.4));
    collar.rotation.x = Math.PI / 2;
    collar.position.y = 1.42;
    g.add(collar);

    // neck
    const neck = new THREE.Mesh(new THREE.CylinderGeometry(0.075, 0.1, 0.2, 12), mat(p.skin));
    neck.position.y = 1.55;
    g.add(neck);

    // ---- head group (gestures pivot here) ----
    const head = new THREE.Group();
    head.position.y = 1.82;
    g.add(head);
    parts.head = head;

    const skull = new THREE.Mesh(new THREE.SphereGeometry(0.45, 32, 24), mat(p.skin, 0.55));
    skull.scale.set(0.94, 1.07, 0.97);
    head.add(skull);
    parts.skull = skull;

    // ears
    for (const s of [-1, 1]) {
      const ear = new THREE.Mesh(new THREE.SphereGeometry(0.055, 10, 8), mat(p.skin, 0.55));
      ear.scale.set(0.5, 1, 0.8);
      ear.position.set(s * 0.425, -0.02, 0.02);
      head.add(ear);
    }

    // nose
    const nose = new THREE.Mesh(new THREE.SphereGeometry(0.038, 10, 8), mat(p.skin, 0.55));
    nose.position.set(0, -0.02, 0.435);
    head.add(nose);

    // hair variants
    if (p.style === "short") {
      const hair = new THREE.Mesh(new THREE.SphereGeometry(0.465, 24, 16, 0, Math.PI * 2, 0, Math.PI * 0.55), mat(p.hair, 0.8));
      hair.position.y = 0.05; hair.scale.set(0.97, 1.0, 0.98);
      head.add(hair);
    } else if (p.style === "bob") {
      const cap = new THREE.Mesh(new THREE.SphereGeometry(0.475, 24, 16, 0, Math.PI * 2, 0, Math.PI * 0.6), mat(p.hair, 0.8));
      cap.position.y = 0.04; head.add(cap);
      for (const s of [-1, 1]) {
        const side = new THREE.Mesh(new THREE.SphereGeometry(0.14, 16, 12), mat(p.hair, 0.8));
        side.scale.set(0.6, 1.45, 0.7);
        side.position.set(s * 0.36, -0.05, 0.0);
        head.add(side);
      }
    } else { // long
      const cap = new THREE.Mesh(new THREE.SphereGeometry(0.475, 24, 16, 0, Math.PI * 2, 0, Math.PI * 0.55), mat(p.hair, 0.8));
      cap.position.y = 0.05; head.add(cap);
      const back = new THREE.Mesh(new THREE.BoxGeometry(0.5, 1.0, 0.22), mat(p.hair, 0.85));
      back.position.set(0, -0.42, -0.32);
      head.add(back);
    }

    // eyes — forward-facing, slightly larger
    parts.eyes = [];
    for (const s of [-1, 1]) {
      const white = new THREE.Mesh(new THREE.SphereGeometry(0.09, 16, 12), mat(0xffffff, 0.3));
      white.position.set(s * 0.165, 0.07, 0.38);
      white.scale.set(1, 1.15, 0.55);
      head.add(white);
      const pupil = new THREE.Mesh(new THREE.SphereGeometry(0.042, 12, 10), mat(0x1a1a2e, 0.3));
      pupil.position.set(s * 0.165, 0.07, 0.445);
      head.add(pupil);
      parts.eyes.push(white);
    }

    // brows
    for (const s of [-1, 1]) {
      const brow = new THREE.Mesh(new THREE.BoxGeometry(0.14, 0.028, 0.02), mat(p.hair, 0.9));
      brow.position.set(s * 0.165, 0.19, 0.42);
      brow.rotation.z = s * -0.15;
      head.add(brow);
    }

    // mouth — jaw that opens for lip-sync
    const mouth = new THREE.Mesh(new THREE.SphereGeometry(0.09, 16, 12), mat(0x8e2f3c, 0.5));
    mouth.scale.set(1.5, 0.2, 0.5);
    mouth.position.set(0, -0.17, 0.425);
    head.add(mouth);
    parts.mouth = mouth;
    const mouthInner = new THREE.Mesh(new THREE.SphereGeometry(0.07, 12, 10), mat(0x5e1f2a, 0.6));
    mouthInner.scale.set(1.35, 0.18, 0.4);
    mouthInner.position.set(0, -0.2, 0.435);
    head.add(mouthInner);
    parts.mouthInner = mouthInner;

    // glasses
    if (p.glasses) {
      const gm = mat(0x222222, 0.4);
      for (const s of [-1, 1]) {
        const ring = new THREE.Mesh(new THREE.TorusGeometry(0.12, 0.012, 8, 24), gm);
        ring.position.set(s * 0.165, 0.07, 0.43);
        head.add(ring);
      }
      const bridge = new THREE.Mesh(new THREE.BoxGeometry(0.09, 0.015, 0.015), gm);
      bridge.position.set(0, 0.07, 0.44);
      head.add(bridge);
    }

    // ---- arms: shoulder pivots, relaxed slightly away + a touch forward ----
    parts.arms = [];
    for (const s of [-1, 1]) {
      const shoulder = new THREE.Group();
      shoulder.position.set(s * (0.42 * b), 1.3, 0);
      g.add(shoulder);
      const arm = new THREE.Mesh(new THREE.CapsuleGeometry(0.08, 0.44, 4, 12), mat(p.cloth, 0.6));
      arm.position.y = -0.33;
      shoulder.add(arm);
      const hand = new THREE.Mesh(new THREE.SphereGeometry(0.095, 14, 10), mat(p.skin, 0.55));
      hand.position.y = -0.6;
      shoulder.add(hand);
      // relaxed pose: hangs at side, elbow slightly forward
      shoulder.rotation.set(0.18, 0, s * 0.3);
      parts.arms.push({ pivot: shoulder, side: s });
    }

    // soft ground shadow disc
    const shadow = new THREE.Mesh(
      new THREE.CircleGeometry(0.72, 32),
      new THREE.MeshBasicMaterial({ color: 0x000000, transparent: true, opacity: 0.25 }));
    shadow.rotation.x = -Math.PI / 2;
    shadow.position.y = 0.005;
    g.add(shadow);

    parts.group = g;
    g.traverse(o => { if (o.isMesh) { o.castShadow = false; o.receiveShadow = false; } });
    return { group: g, parts };
  }

  /* Arm pose targets per state — lerped each frame for smooth body language. */
  function armTargets(st, t) {
    // returns {armIndex: {z, x}} rotations; side s=-1 is left, +1 right.
    // raise = -s * angle (negative z lifts that side outward/up)
    const T = {};
    for (const s of [-1, 1]) {
      const key = s === -1 ? 0 : 1;
      let z = s * 0.3, x = 0.18; // relaxed
      if (st === "listening") { z = s * 0.2; x = 0.3; }          // attentive, arms slightly forward
      if (st === "thinking") {
        if (s === 1) { z = -0.9; x = -0.7; }                     // right hand up toward chin
        else { z = s * 0.18; x = 0.35; }
      }
      T[key] = { z, x };
    }
    // speaking gesture overrides one arm while _gestureT active
    if (st === "speaking" && SharpAvatar3D._gestureT >= 0) {
      const gi = SharpAvatar3D._gestureArm % 2;
      const s = gi === 0 ? -1 : 1;
      const k = Math.sin(Math.min(SharpAvatar3D._gestureT, 1) * Math.PI);
      T[gi] = { z: -s * (0.3 + k * 1.4), x: 0.18 - k * 0.9 };
    }
    return T;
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
      for (const e of P.eyes || []) e.scale.y = k * 1.15;
    } else for (const e of P.eyes || []) e.scale.y = 1.15;

    // head pose targets per state
    let hx = 0, hz = 0, headY = 0;
    if (speaking) {
      hx = Math.sin(t * 2.2) * 0.05 + Math.sin(t * 5.1) * 0.03;   // nods with phrases
      hz = Math.sin(t * 1.4) * 0.04;
      headY = Math.abs(Math.sin(t * 2.6)) * 0.015;
    } else if (st === "thinking") {
      hx = -0.14 + Math.sin(t * 1.8) * 0.03;                      // looks up, pondering
      hz = 0.16;                                                  // head tilt
    } else if (st === "listening") {
      hx = 0.1;                                                   // attentive forward
      hz = Math.sin(t * 1.1) * 0.03;
      headY = Math.sin(t * 1.3) * 0.012;
    } else {
      hx = Math.sin(t * 0.5) * 0.03;                              // idle curious drift
      hz = Math.sin(t * 0.37) * 0.025;
    }
    P.head.rotation.x += (hx - P.head.rotation.x) * 0.12;
    P.head.rotation.z += (hz - P.head.rotation.z) * 0.12;
    P.head.position.y += ((1.82 + headY) - P.head.position.y) * 0.12;

    // mouth lip-sync — syllable-rate oscillation while speaking
    let target = 0;
    if (speaking) {
      const syll = Math.sin(t * 11) * 0.5 + Math.sin(t * 23 + 1.3) * 0.35 + Math.sin(t * 5.7) * 0.4;
      target = 0.25 + Math.abs(syll) * 0.75;
    }
    SharpAvatar3D._mouthOpen += (target - SharpAvatar3D._mouthOpen) * 0.35;
    const mo = SharpAvatar3D._mouthOpen;
    if (P.mouth) { P.mouth.scale.y = 0.2 + mo * 1.6; P.mouth.scale.x = 1.5 - mo * 0.3; }
    if (P.mouthInner) { P.mouthInner.scale.y = 0.18 + mo * 1.4; }

    // ---- body language ----
    // gesture scheduling while speaking — alternate arms like a real speaker
    if (speaking) {
      SharpAvatar3D._nextGesture -= 1 / 60;
      if (SharpAvatar3D._nextGesture <= 0) {
        SharpAvatar3D._gestureArm = 1 - SharpAvatar3D._gestureArm; // alternate L/R
        SharpAvatar3D._gestureT = 0;
        SharpAvatar3D._nextGesture = 1.8 + Math.random() * 2.2;
      }
    } else if (SharpAvatar3D._gestureT >= 0) {
      SharpAvatar3D._gestureT = -1;
    }
    if (SharpAvatar3D._gestureT >= 0 && SharpAvatar3D._gestureT < 1)
      SharpAvatar3D._gestureT += 1 / 60 / 0.9;
    else if (SharpAvatar3D._gestureT >= 1) SharpAvatar3D._gestureT = -1;

    // whole-body pose: weight shift, listening lean, thinking hunch
    const G = P.group;
    if (G) {
      const swayZ = Math.sin(t * 0.45) * 0.022;                     // idle weight shift
      const swayX = st === "listening" ? 0.05 : st === "thinking" ? -0.03 : Math.sin(t * 0.4) * 0.015;
      G.rotation.z += (swayZ - G.rotation.z) * 0.06;
      G.rotation.x += (swayX - G.rotation.x) * 0.06;
      G.rotation.y = Math.sin(t * 0.5) * 0.06;
      G.position.x += (Math.sin(t * 0.4) * 0.012 - G.position.x) * 0.08;
      G.position.y *= 0.9;
    }

    // arm poses lerp
    const targets = armTargets(st, t);
    P.arms.forEach((a, i) => {
      const tg = targets[i] || { z: a.side * 0.3, x: 0.18 };
      a.pivot.rotation.z += (tg.z - a.pivot.rotation.z) * 0.1;
      a.pivot.rotation.x += (tg.x - a.pivot.rotation.x) * 0.1;
    });

    SharpAvatar3D._renderer.render(SharpAvatar3D._scene, SharpAvatar3D._camera);
  }

  function teardown() {
    if (SharpAvatar3D._ro) { SharpAvatar3D._ro.disconnect(); SharpAvatar3D._ro = null; }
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
      const camera = new THREE.PerspectiveCamera(36, w / h, 0.1, 20);
      camera.position.set(0, 1.45, 3.6);
      camera.lookAt(0, 1.3, 0);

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

      // keep rendering crisp when the container resizes (voice-chat fullscreen mode)
      SharpAvatar3D._ro = new ResizeObserver(() => {
        if (!SharpAvatar3D._renderer || !container.isConnected) return;
        const nw = container.clientWidth, nh = container.clientHeight;
        if (!nw || !nh) return;
        SharpAvatar3D._renderer.setSize(nw, nh);
        SharpAvatar3D._camera.aspect = nw / nh;
        SharpAvatar3D._camera.updateProjectionMatrix();
      });
      SharpAvatar3D._ro.observe(container);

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
