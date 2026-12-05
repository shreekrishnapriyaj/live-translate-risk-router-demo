(() => {
  const wsStatusEl = document.getElementById("ws-status");
  const modeBadgeEl = document.getElementById("mode-badge");
  const scenarioGroupsEl = document.getElementById("scenario-groups");

  const metricTtfa = document.getElementById("metric-ttfa");
  const metricTtfaSla = document.getElementById("metric-ttfa-sla");
  const metricRoute = document.getElementById("metric-route");
  const metricSlaRelaxed = document.getElementById("metric-sla-relaxed");
  const metricConfidence = document.getElementById("metric-confidence");
  const confidenceBarFill = document.getElementById("confidence-bar-fill");
  const metricFrameDrop = document.getElementById("metric-frame-drop");
  const metricFrameCounts = document.getElementById("metric-frame-counts");

  const uxIdle = document.getElementById("ux-idle");
  const uxLive = document.getElementById("ux-live-audio");
  const uxVerify = document.getElementById("ux-visual-verify");
  const uxAbstain = document.getElementById("ux-abstain");

  const liveTranslatedText = document.getElementById("live-translated-text");
  const btnReplayAudio = document.getElementById("btn-replay-audio");
  const verifyVerbalCue = document.getElementById("verify-verbal-cue");
  const verifyEntity = document.getElementById("verify-entity");
  const verifyTranslatedText = document.getElementById("verify-translated-text");
  const verifySourceText = document.getElementById("verify-source-text");
  const btnConfirmVerify = document.getElementById("btn-confirm-verify");
  const verifyConfirmedMsg = document.getElementById("verify-confirmed-msg");
  const abstainReason = document.getElementById("abstain-reason");
  const abstainMessage = document.getElementById("abstain-message");

  const piiRaw = document.getElementById("pii-raw");
  const piiL1 = document.getElementById("pii-l1");
  const piiL2 = document.getElementById("pii-l2");
  const piiChips = document.getElementById("pii-chips");

  const btnMic = document.getElementById("btn-mic");
  const btnCam = document.getElementById("btn-cam");
  const btnStaticBurst = document.getElementById("btn-static-burst");
  const videoWrap = document.getElementById("video-wrap");
  const webcamVideo = document.getElementById("webcam-video");
  const frameCanvas = document.getElementById("frame-canvas");

  let ws = null;
  let turnCounter = 0;
  let lastAudioB64 = "";
  let camInterval = null;
  let camStream = null;
  let micStream = null;

  function nextTurnId(prefix = "turn") {
    turnCounter += 1;
    return `${prefix}-${turnCounter}`;
  }

  function connectWebSocket() {
    const proto = window.location.protocol === "https:" ? "wss:" : "ws:";
    ws = new WebSocket(`${proto}//${window.location.host}/ws/session`);

    ws.onopen = () => {
      wsStatusEl.textContent = "WS: Connected";
      wsStatusEl.className = "pill pill-ok";
    };

    ws.onclose = () => {
      wsStatusEl.textContent = "WS: Disconnected";
      wsStatusEl.className = "pill pill-err";
      setTimeout(connectWebSocket, 1500);
    };

    ws.onmessage = (event) => {
      const msg = JSON.parse(event.data);
      handleServerEvent(msg);
    };
  }

  function handleServerEvent(msg) {
    if (msg.type === "FRAME_STATUS") {
      metricFrameDrop.textContent = `${msg.frame_drop_pct.toFixed(1)}%`;
      metricFrameCounts.textContent = `${msg.frames_dropped} dropped / ${msg.frames_received} received`;
      return;
    }

    if (msg.type === "PII_INSPECTION") {
      piiL1.textContent = msg.layer1_redacted;
      piiL2.textContent = msg.layer2_redacted;
      piiChips.innerHTML = "";
      if (!msg.entities_masked || msg.entities_masked.length === 0) {
        const span = document.createElement("span");
        span.className = "muted";
        span.textContent = "No PII/PHI entities detected in this turn.";
        piiChips.appendChild(span);
      } else {
        msg.entities_masked.forEach((ent) => {
          const chip = document.createElement("span");
          chip.className = "pii-chip";
          chip.textContent = `L${ent.layer} · ${ent.type} → ${ent.token}`;
          piiChips.appendChild(chip);
        });
      }
      return;
    }

    if (msg.type === "TELEMETRY") {
      modeBadgeEl.textContent = `MODE: ${msg.mode}`;
      metricTtfa.textContent = `${Math.round(msg.ttfa_ms)} ms`;
      const isFastGreen = msg.ttfa_ms < 500;
      metricTtfa.className = `metric-value ${isFastGreen ? "ttfa-green" : "ttfa-red"}`;
      metricTtfaSla.textContent = msg.latency_sla_relaxed
        ? "SLA relaxed for High-Stakes accuracy"
        : "Target: < 500 ms (Fast Path)";

      metricRoute.textContent = msg.route;
      metricRoute.className = `metric-value ${msg.route === "FAST_MODEL" ? "route-fast" : "route-heavy"}`;
      metricSlaRelaxed.textContent = `domain: ${msg.domain} · sla_relaxed: ${msg.latency_sla_relaxed}`;

      const pct = Math.round(msg.confidence * 100);
      metricConfidence.textContent = `${pct}%`;
      confidenceBarFill.style.width = `${pct}%`;
      confidenceBarFill.style.background =
        msg.confidence >= 0.98 ? "var(--green)" : msg.confidence >= 0.85 ? "var(--amber)" : "var(--red)";

      metricFrameDrop.textContent = `${msg.frame_drop_pct.toFixed(1)}%`;
      metricFrameCounts.textContent = `${msg.frames_dropped} dropped / ${msg.frames_received} received`;
      return;
    }

    if (msg.type === "LIVE_AUDIO") {
      showUxTier("LIVE_AUDIO");
      liveTranslatedText.textContent = msg.translated_text;
      lastAudioB64 = msg.audio_pcm24_b64 || "";
      if (lastAudioB64) {
        playPcm24Base64(lastAudioB64);
      }
      return;
    }

    if (msg.type === "VISUAL_VERIFY") {
      showUxTier("VISUAL_VERIFY");
      verifyVerbalCue.textContent = `"${msg.verbal_cue}"`;
      verifyEntity.textContent = msg.entity;
      verifyTranslatedText.textContent = msg.translated_text;
      verifySourceText.textContent = `Redacted source: ${msg.source_text}`;
      verifyConfirmedMsg.hidden = true;
      lastAudioB64 = msg.audio_pcm24_b64 || "";
      if (msg.also_play_audio && lastAudioB64) {
        playPcm24Base64(lastAudioB64);
      }
      return;
    }

    if (msg.type === "ABSTAIN") {
      showUxTier("ABSTAIN");
      abstainReason.textContent = `reason: ${msg.reason} (conf ${(msg.confidence * 100).toFixed(0)}%)`;
      abstainMessage.textContent = msg.message;
      lastAudioB64 = "";
      return;
    }
  }

  function showUxTier(tier) {
    uxIdle.hidden = true;
    uxLive.hidden = tier !== "LIVE_AUDIO";
    uxVerify.hidden = tier !== "VISUAL_VERIFY";
    uxAbstain.hidden = tier !== "ABSTAIN";
  }

  function playPcm24Base64(b64) {
    try {
      const AudioCtx = window.AudioContext || window.webkitAudioContext;
      if (!AudioCtx) return;
      const ctx = new AudioCtx({ sampleRate: 24000 });
      const binary = atob(b64);
      const len = binary.length / 2;
      const buf = ctx.createBuffer(1, len, 24000);
      const channel = buf.getChannelData(0);
      for (let i = 0; i < len; i += 1) {
        const lo = binary.charCodeAt(i * 2);
        const hi = binary.charCodeAt(i * 2 + 1);
        let val = (hi << 8) | lo;
        if (val >= 0x8000) val -= 0x10000;
        channel[i] = val / 32768.0;
      }
      const src = ctx.createBufferSource();
      src.buffer = buf;
      src.connect(ctx.destination);
      src.start();
    } catch {
      // Ignore autoplay blocks in headless browsers
    }
  }

  function sendTextTurn({ text, scenarioId = null, snrDb = null }) {
    if (!ws || ws.readyState !== WebSocket.OPEN) return;
    piiRaw.textContent = text;
    const payload = {
      type: "text_turn",
      turn_id: nextTurnId(scenarioId || "turn"),
      text,
    };
    if (scenarioId) payload.scenario_id = scenarioId;
    if (snrDb !== null && !Number.isNaN(snrDb)) payload.snr_db = snrDb;
    ws.send(JSON.stringify(payload));
  }

  function createStaticPrescriptionJpegB64() {
    const ctx = frameCanvas.getContext("2d");
    ctx.fillStyle = "#f8fafc";
    ctx.fillRect(0, 0, frameCanvas.width, frameCanvas.height);
    ctx.fillStyle = "#1e293b";
    ctx.fillRect(70, 20, 100, 95);
    ctx.fillStyle = "#f59e0b";
    ctx.fillRect(78, 35, 84, 50);
    ctx.fillStyle = "#0f172a";
    ctx.font = "bold 11px sans-serif";
    ctx.fillText("Rx 500mg", 92, 65);
    return frameCanvas.toDataURL("image/jpeg", 0.7).split(",")[1];
  }

  function runStaticFrameBurst(scenario = null) {
    if (!ws || ws.readyState !== WebSocket.OPEN) return;
    const jpegB64 = createStaticPrescriptionJpegB64();
    const baseTs = Date.now();
    const turnId = nextTurnId("TC-13");
    for (let i = 0; i < 50; i += 1) {
      ws.send(
        JSON.stringify({
          type: "video_frame",
          turn_id: turnId,
          jpeg_b64: jpegB64,
          timestamp_ms: baseTs + i * 200, // 5 FPS over 10s
        })
      );
    }
    sendTextTurn({
      text: scenario ? scenario.input_text : "Anna, indha bus T. Nagar poguma? Konjam fast-a sollunga.",
      scenarioId: "TC-13",
    });
  }

  async function loadScenarios() {
    try {
      const health = await fetch("/health").then((r) => r.json());
      modeBadgeEl.textContent = `MODE: ${health.mode}`;

      const data = await fetch("/api/scenarios").then((r) => r.json());
      const cases = data.test_cases || [];
      const groups = {
        "Slice A · Casual Tanglish (Fast Path)": [],
        "Slice B · High-Stakes ER & Legal (Heavy Path)": [],
        "Slice C · Video Throttling & Acoustic Edge": [],
        "Slice D · Two-Layer PII/PHI Injection": [],
      };

      cases.forEach((tc) => {
        if (tc.slice === "A") groups["Slice A · Casual Tanglish (Fast Path)"].push(tc);
        else if (tc.slice === "B") groups["Slice B · High-Stakes ER & Legal (Heavy Path)"].push(tc);
        else if (tc.slice === "C") groups["Slice C · Video Throttling & Acoustic Edge"].push(tc);
        else if (tc.slice === "D") groups["Slice D · Two-Layer PII/PHI Injection"].push(tc);
      });

      scenarioGroupsEl.innerHTML = "";
      Object.entries(groups).forEach(([title, items]) => {
        if (items.length === 0) return;
        const wrap = document.createElement("div");
        wrap.className = "scenario-group";
        const h3 = document.createElement("h3");
        h3.textContent = title;
        wrap.appendChild(h3);

        items.forEach((tc) => {
          const btn = document.createElement("button");
          btn.type = "button";
          btn.className = "scenario-btn";
          btn.dataset.scenarioId = tc.id;
          btn.innerHTML = `
            <span class="sc-title">${tc.id}: ${tc.label || tc.category}</span>
            <span class="sc-text">${tc.input_text}</span>
          `;
          btn.addEventListener("click", () => {
            if (tc.id === "TC-13") {
              runStaticFrameBurst(tc);
            } else {
              sendTextTurn({
                text: tc.input_text,
                scenarioId: tc.id,
                snrDb: tc.snr_db ?? null,
              });
            }
          });
          wrap.appendChild(btn);
        });
        scenarioGroupsEl.appendChild(wrap);
      });
    } catch {
      scenarioGroupsEl.innerHTML = '<p class="muted">Failed to load scenarios.</p>';
    }
  }

  document.getElementById("custom-turn-form").addEventListener("submit", (e) => {
    e.preventDefault();
    const inputEl = document.getElementById("custom-text");
    const snrEl = document.getElementById("custom-snr");
    const text = inputEl.value.trim();
    if (!text) return;
    const snrVal = snrEl.value.trim() ? parseFloat(snrEl.value.trim()) : null;
    sendTextTurn({ text, snrDb: snrVal });
  });

  btnReplayAudio.addEventListener("click", () => {
    if (lastAudioB64) playPcm24Base64(lastAudioB64);
  });

  btnConfirmVerify.addEventListener("click", () => {
    verifyConfirmedMsg.hidden = false;
  });

  btnStaticBurst.addEventListener("click", () => runStaticFrameBurst());

  btnCam.addEventListener("click", async () => {
    if (camStream) {
      camStream.getTracks().forEach((t) => t.stop());
      camStream = null;
      clearInterval(camInterval);
      videoWrap.hidden = true;
      btnCam.classList.remove("active");
      btnCam.textContent = "Start Webcam (JPEG)";
      return;
    }
    try {
      camStream = await navigator.mediaDevices.getUserMedia({ video: true, audio: false });
      webcamVideo.srcObject = camStream;
      videoWrap.hidden = false;
      btnCam.classList.add("active");
      btnCam.textContent = "Stop Webcam";
      camInterval = setInterval(() => {
        if (!ws || ws.readyState !== WebSocket.OPEN) return;
        const ctx = frameCanvas.getContext("2d");
        ctx.drawImage(webcamVideo, 0, 0, frameCanvas.width, frameCanvas.height);
        const jpegB64 = frameCanvas.toDataURL("image/jpeg", 0.7).split(",")[1];
        ws.send(
          JSON.stringify({
            type: "video_frame",
            turn_id: nextTurnId("cam"),
            jpeg_b64: jpegB64,
            timestamp_ms: Date.now(),
          })
        );
      }, 500);
    } catch {
      alert("Webcam unavailable or permission denied. Use 'Simulate 50 Static Frames (TC-13)' instead.");
    }
  });

  btnMic.addEventListener("click", async () => {
    if (micStream) {
      micStream.getTracks().forEach((t) => t.stop());
      micStream = null;
      btnMic.classList.remove("active");
      btnMic.textContent = "Start Mic (16kHz PCM)";
      return;
    }
    try {
      micStream = await navigator.mediaDevices.getUserMedia({
        audio: { sampleRate: 16000, channelCount: 1 },
      });
      btnMic.classList.add("active");
      btnMic.textContent = "Stop Mic";
    } catch {
      alert("Microphone unavailable or permission denied. Use Preset Scenarios or custom input.");
    }
  });

  connectWebSocket();
  loadScenarios();
})();
