/* In-App Shadowing Studio (zero-build vanilla JS, Raspberry Pi & iOS PWA friendly).
 *
 * - YouTube IFrame API streams video directly from YouTube (no Pi bandwidth/storage).
 * - Offline TTS drills & custom plain-text clips play via browser SpeechSynthesis.
 * - Voice recording stays 100% client-side in memory Blobs (never uploaded to Pi SD card).
 * - Echo Pause mode pauses playback before recording to avoid iOS PWA audio ducking.
 * - All transcript/dictionary text is rendered safely via textContent (never raw innerHTML).
 */
(function () {
  "use strict";

  var SPEEDS = [0.7, 0.85, 1.0, 1.15];
  var KARAOKE_KEY = "english-hub-studio-karaoke";
  var AUTOSCROLL_KEY = "english-hub-studio-autoscroll";
  var ECHO_RATIO_KEY = "english-hub-studio-echo-ratio";
  var ECHO_MIN = 0.5;
  var ECHO_MAX = 3.0;
  var ECHO_STEP = 0.25;
  var storedKaraoke = false;
  var storedAutoScroll = true;
  var storedEchoRatio = 1.25;
  try { storedKaraoke = localStorage.getItem(KARAOKE_KEY) === "1"; } catch (e) {}
  try {
    var rawAuto = localStorage.getItem(AUTOSCROLL_KEY);
    if (rawAuto !== null) storedAutoScroll = rawAuto === "1";
  } catch (e) {}
  try {
    var rawRatio = parseFloat(localStorage.getItem(ECHO_RATIO_KEY));
    if (!isNaN(rawRatio)) {
      storedEchoRatio = Math.max(ECHO_MIN, Math.min(ECHO_MAX, Math.round(rawRatio / ECHO_STEP) * ECHO_STEP));
    }
  } catch (e) {}
  var state = {
    curated: [],
    myClips: [],
    libTab: "curated",
    levelFilter: "All",
    clip: null,
    segIdx: 0,
    speed: 1.0,
    karaoke: storedKaraoke,
    autoScroll: storedAutoScroll,
    showVi: true,
    blind: false,
    echoMode: true,
    echoRatio: storedEchoRatio,
    loopOne: false,
    playing: false,
    inEcho: false,
    echoTimer: null,
    echoInterval: null,
    syncTimer: null,
    seekGuardUntil: 0,
    stopAt: null,
    onStopAtReached: null,
    compareTimer: null,
    practiced: {},       // { segIdx: true }
    reps: 0,
    savedWords: [],      // words pushed to Anki during this session
    recordings: {},      // { segIdx: { blob, url } }
    mediaRecorder: null,
    recChunks: [],
    recStream: null,
    recSegIdx: null,
    recGen: 0,
    needsAudioRecover: false,
    playbackAudio: null,
    compareAbort: false,
    finishConf: 2,
    ytPlayer: null,
    ytReady: false,
    ytApiPromise: null,
    ttsUtterance: null,
    ttsWordTimer: null,
    activeWordIdx: -1,
    popoverWord: "",
    popoverIpa: ""
  };

  function $(id) { return document.getElementById(id); }

  function fmtTime(sec) {
    if (sec === null || sec === undefined || isNaN(sec)) return "—";
    var s = Math.max(0, Math.floor(sec));
    var m = Math.floor(s / 60);
    var r = s % 60;
    return m + ":" + (r < 10 ? "0" : "") + r;
  }

  function toast(msg, ms) {
    if (window.Hub && Hub.toast) Hub.toast(msg, ms);
  }

  function api(method, url, body) {
    return window.Hub.api(method, url, body);
  }

  function currentSeg() {
    if (!state.clip || !state.clip.segments.length) return null;
    return state.clip.segments[state.segIdx] || null;
  }

  function hasTimestamps() {
    var seg = currentSeg();
    return !!(seg && seg.start !== null && seg.start !== undefined);
  }

  function isYouTubeClip() {
    return !!(state.clip && state.clip.sourceType === "youtube" && state.clip.youtubeId);
  }

  function useTTSPlayback() {
    return !isYouTubeClip() || !hasTimestamps();
  }

  // ---- YouTube IFrame API (lazy loaded) --------------------------------------

  function loadYTApi() {
    if (window.YT && window.YT.Player) return Promise.resolve();
    if (state.ytApiPromise) return state.ytApiPromise;
    state.ytApiPromise = new Promise(function (resolve, reject) {
      var prev = window.onYouTubeIframeAPIReady;
      window.onYouTubeIframeAPIReady = function () {
        if (typeof prev === "function") prev();
        resolve();
      };
      var tag = document.createElement("script");
      tag.src = "https://www.youtube.com/iframe_api";
      tag.onerror = function () {
        state.ytApiPromise = null;
        reject(new Error("Could not load YouTube Player API."));
      };
      document.head.appendChild(tag);
    });
    return state.ytApiPromise;
  }

  function destroyYT() {
    if (state.ytPlayer) {
      try { state.ytPlayer.destroy(); } catch (e) {}
      state.ytPlayer = null;
    }
    state.ytReady = false;
  }

  function mountYT(videoId) {
    var wrap = $("stYtWrap");
    wrap.hidden = false;
    wrap.innerHTML = "";
    var target = document.createElement("div");
    target.id = "stYtMount";
    wrap.appendChild(target);
    destroyYT();

    return loadYTApi().then(function () {
      return new Promise(function (resolve) {
        state.ytPlayer = new window.YT.Player("stYtMount", {
          videoId: videoId,
          playerVars: {
            playsinline: 1,
            rel: 0,
            modestbranding: 1,
            origin: location.origin
          },
          events: {
            onReady: function (ev) {
              var iframe = ev.target.getIframe && ev.target.getIframe();
              if (iframe) iframe.setAttribute("referrerpolicy", "strict-origin-when-cross-origin");
              state.ytReady = true;
              try { ev.target.setPlaybackRate(state.speed); } catch (e) {}
              resolve();
            },
            onStateChange: function (ev) {
              if (ev.data === window.YT.PlayerState.PLAYING) {
                state.playing = true;
                try {
                  if (typeof ev.target.getPlaybackRate === "function" && ev.target.getPlaybackRate() !== state.speed) {
                    ev.target.setPlaybackRate(state.speed);
                  }
                } catch (e) {}
                renderPlayButton();
                startSyncLoop();
              } else if (ev.data === window.YT.PlayerState.PAUSED || ev.data === window.YT.PlayerState.ENDED) {
                state.playing = false;
                renderPlayButton();
                stopSyncLoop();
              }
            }
          }
        });
      });
    }).catch(function (e) {
      toast(e.message, 4000);
    });
  }

  // ---- Audio / TTS / Sync ----------------------------------------------------

  function stopEcho() {
    state.inEcho = false;
    clearTimeout(state.echoTimer);
    clearInterval(state.echoInterval);
    state.echoTimer = null;
    state.echoInterval = null;
    var bar = $("stEchoBar");
    if (bar) bar.hidden = true;
  }

  function stopSyncLoop() {
    if (state.syncTimer) {
      clearInterval(state.syncTimer);
      state.syncTimer = null;
    }
  }

  function stopTTS() {
    clearTimeout(state.ttsWordTimer);
    state.ttsWordTimer = null;
    if (window.speechSynthesis) {
      try { window.speechSynthesis.cancel(); } catch (e) {}
    }
    state.ttsUtterance = null;
  }

  function stopPlaybackAudio() {
    state.compareAbort = true;
    clearTimeout(state.compareTimer);
    state.compareTimer = null;
    if (state.playbackAudio) {
      try { state.playbackAudio.pause(); } catch (e) {}
      state.playbackAudio = null;
    }
  }

  function pauseYouTubeOnly() {
    stopSyncLoop();
    if (state.ytReady && state.ytPlayer && typeof state.ytPlayer.pauseVideo === "function") {
      try { state.ytPlayer.pauseVideo(); } catch (e) {}
    }
    state.playing = false;
    renderPlayButton();
  }

  function pauseAll() {
    stopEcho();
    stopTTS();
    stopPlaybackAudio();
    state.stopAt = null;
    state.onStopAtReached = null;
    pauseYouTubeOnly();
  }

  function playYouTubeSegment(startSec, stopAtSec, onStopReached) {
    if (!state.ytReady || !state.ytPlayer) {
      toast("Video player is still loading…");
      return;
    }
      state.stopAt = stopAtSec !== undefined ? stopAtSec : null;
    state.onStopAtReached = typeof onStopReached === "function" ? onStopReached : null;
    var s = Math.max(0, startSec || 0);
    state.seekGuardUntil = Date.now() + 400;
    try {
      if (typeof state.ytPlayer.unMute === "function") state.ytPlayer.unMute();
      if (typeof state.ytPlayer.getVolume === "function" && state.ytPlayer.getVolume() === 0 && typeof state.ytPlayer.setVolume === "function") {
        state.ytPlayer.setVolume(100);
      }
      if (state.needsAudioRecover && state.clip && state.clip.youtubeId && typeof state.ytPlayer.loadVideoById === "function") {
        state.needsAudioRecover = false;
        state.ytPlayer.loadVideoById({ videoId: state.clip.youtubeId, startSeconds: s });
      } else {
        state.ytPlayer.setPlaybackRate(state.speed);
        state.ytPlayer.seekTo(s, true);
        state.ytPlayer.playVideo();
      }
      state.playing = true;
      renderPlayButton();
      startSyncLoop();
    } catch (e) {
      toast("Could not start video playback: " + e.message);
    }
  }

  function findSegmentAtTime(t) {
    if (!state.clip || !state.clip.segments.length) return -1;
    var segs = state.clip.segments;
    var best = -1;
    for (var i = 0; i < segs.length; i++) {
      var s0 = segs[i].start;
      var s1 = segs[i].end;
      if (s0 === null || s1 === null) continue;
      if (t >= s0 - 0.05 && t <= s1 + 0.1) best = i;
      else if (t >= s0 - 0.05) best = i;
      else if (s0 > t + 0.05) break;
    }
    return best;
  }

  function startSyncLoop() {
    stopSyncLoop();
    state.syncTimer = setInterval(function () {
      if (!state.clip || !state.ytReady || !state.ytPlayer) return;
      var t;
      try { t = state.ytPlayer.getCurrentTime(); } catch (e) { return; }
      var seg = currentSeg();
      if (!seg) return;

      // Ignore stale getCurrentTime() readings immediately after seekTo()/loadVideoById().
      if (Date.now() < state.seekGuardUntil) return;

      // Seamless continuous playback: NEVER pause or seekTo() between sentences!
      var seamless = state.stopAt === null && !state.echoMode && !state.loopOne;
      if (seamless) {
        var curIdx = findSegmentAtTime(t);
        if (curIdx !== -1 && curIdx !== state.segIdx) {
          if (curIdx === state.segIdx + 1) {
            markPracticed(state.segIdx);
            state.reps += 1;
            renderStats();
          }
          state.segIdx = curIdx;
          clearWordHighlight();
          renderFocus();
          renderRecordBar();
          renderTranscriptActive();
          seg = currentSeg();
        }
        if (state.karaoke && seg) highlightWordAtTime(seg, t);
        return;
      }

      // Drill mode (Echo Pause, Loop 1, or Compare): follow manual scrubs first.
      if (state.stopAt === null && seg.start !== null && seg.end !== null) {
        if (t < seg.start - 0.8 || t > seg.end + 0.8) {
          var jumped = findSegmentAtTime(t);
          if (jumped !== -1 && jumped !== state.segIdx) {
            state.segIdx = jumped;
            clearWordHighlight();
            renderFocus();
            renderRecordBar();
            renderTranscriptActive();
            return;
          }
        }
      }

      // Optional karaoke word highlight (off by default)
      if (state.karaoke) highlightWordAtTime(seg, t);

      // Reached end of current sentence?
      var segEnd = seg.end !== null ? seg.end : null;
      var targetStop = state.stopAt !== null ? state.stopAt : segEnd;
      if (targetStop !== null && t >= targetStop - 0.04) {
        if (state.stopAt !== null) {
          var cb = state.onStopAtReached;
          state.stopAt = null;
          state.onStopAtReached = null;
          pauseYouTubeOnly();
          if (cb) cb();
          return;
        }
        onSegmentEnded();
      }
    }, 80);
  }

  function clearWordHighlight() {
    if (state.activeWordIdx === -1) return;
    state.activeWordIdx = -1;
    document.querySelectorAll("#stFocusEn .word").forEach(function (el) {
      el.removeAttribute("data-active");
    });
  }

  function highlightWordAtTime(seg, t) {
    if (!state.karaoke) {
      clearWordHighlight();
      return;
    }
    var words = seg.words || [];
    var idx = -1;
    for (var i = 0; i < words.length; i++) {
      var wt = words[i].t;
      if (wt === null || wt === undefined) continue;
      var endT = words[i].d ? wt + words[i].d : (i + 1 < words.length && words[i + 1].t !== null ? words[i + 1].t : (seg.end || wt + 0.3));
      if (t >= wt - 0.03 && t <= endT + 0.08) {
        idx = i;
        break;
      }
    }
    if (idx !== state.activeWordIdx) {
      state.activeWordIdx = idx;
      var els = document.querySelectorAll("#stFocusEn .word");
      els.forEach(function (el, i) {
        if (i === idx) el.setAttribute("data-active", "1");
        else el.removeAttribute("data-active");
      });
    }
  }

  function markPracticed(idx) {
    state.practiced[idx] = true;
    renderStats();
    var row = document.querySelector('.tr-row[data-idx="' + idx + '"]');
    if (row) {
      var chk = row.querySelector(".tr-check");
      if (chk) chk.textContent = "✓";
    }
  }

  function formatRatio(r) {
    var s = Number(r).toFixed(2).replace(/\.?0+$/, "");
    return s + "×";
  }

  function renderEchoRatio() {
    var valEl = $("stEchoRatioVal");
    var downBtn = $("stEchoDown");
    var upBtn = $("stEchoUp");
    var wrap = $("stEchoRatioWrap");
    if (valEl) valEl.textContent = formatRatio(state.echoRatio);
    if (wrap) wrap.setAttribute("data-disabled", state.echoMode ? "0" : "1");
    if (downBtn) downBtn.disabled = !state.echoMode || state.echoRatio <= ECHO_MIN;
    if (upBtn) upBtn.disabled = !state.echoMode || state.echoRatio >= ECHO_MAX;
  }

  function triggerEchoThenAdvance(durationSec) {
    stopEcho();
    state.inEcho = true;
    var effectiveDur = durationSec / (state.speed || 1);
    var echoMs = Math.max(1000, Math.min(30000, Math.round(effectiveDur * state.echoRatio * 1000)));
    var bar = $("stEchoBar");
    var fill = $("stEchoFill");
    var lbl = $("stEchoLabel");
    bar.hidden = false;
    fill.style.width = "0%";
    var start = Date.now();
    lbl.textContent = "Your turn — shadow out loud (" + (echoMs / 1000).toFixed(1) + "s · " + formatRatio(state.echoRatio) + ")";
    state.echoInterval = setInterval(function () {
      var pct = Math.min(100, Math.round(((Date.now() - start) / echoMs) * 100));
      fill.style.width = pct + "%";
    }, 80);
    state.echoTimer = setTimeout(function () {
      stopEcho();
      if (state.loopOne) {
        playCurrentSegment(true);
      } else if (state.segIdx + 1 < state.clip.segments.length) {
        goToSegment(state.segIdx + 1, true);
      }
    }, echoMs);
  }

  function onSegmentEnded() {
    var seg = currentSeg();
    if (!seg) return;
    markPracticed(state.segIdx);
    state.reps += 1;
    renderStats();

    var dur = (seg.start !== null && seg.end !== null) ? Math.max(1.2, seg.end - seg.start) : Math.max(2.0, seg.text.split(/\s+/).length * 0.42);
    if (!state.echoMode && !state.loopOne) {
      if (state.segIdx + 1 < state.clip.segments.length) {
        if (useTTSPlayback()) {
          goToSegment(state.segIdx + 1, true);
        } else {
          // Continuous YouTube mode: advance UI without pausing or re-seeking.
          state.segIdx += 1;
          clearWordHighlight();
          renderFocus();
          renderRecordBar();
          renderTranscriptActive();
        }
      } else {
        pauseYouTubeOnly();
      }
      return;
    }

    pauseYouTubeOnly();
    if (state.echoMode) {
      triggerEchoThenAdvance(dur);
    } else if (state.loopOne) {
      playCurrentSegment(false);
    }
  }

  function playCurrentSegment(isRepeat) {
    var seg = currentSeg();
    if (!seg) return;
    stopEcho();
    stopPlaybackAudio();
    stopTTS();
    state.stopAt = null;
    if (isRepeat) {
      state.reps += 1;
      markPracticed(state.segIdx);
      renderStats();
    }

    if (useTTSPlayback()) {
      playTTS(seg);
      return;
    }
    playYouTubeSegment(seg.start, null, null);
  }

  function playTTS(seg, onDone) {
    if (!window.speechSynthesis) {
      toast("Speech synthesis isn't supported in this browser.");
      return;
    }
    stopTTS();
    var u = new SpeechSynthesisUtterance(seg.text);
    u.lang = state.clip && state.clip.accent === "UK" ? "en-GB" : "en-US";
    u.rate = state.speed;
    u.onboundary = function (ev) {
      if (!state.karaoke || typeof ev.charIndex !== "number") return;
      var before = seg.text.slice(0, ev.charIndex);
      var wIdx = before.trim() ? before.trim().split(/\s+/).length : 0;
      if (wIdx !== state.activeWordIdx) {
        state.activeWordIdx = wIdx;
        document.querySelectorAll("#stFocusEn .word").forEach(function (el, i) {
          if (i === wIdx) el.setAttribute("data-active", "1");
          else el.removeAttribute("data-active");
        });
      }
    };
    u.onend = function () {
      state.playing = false;
      state.activeWordIdx = -1;
      renderPlayButton();
      document.querySelectorAll("#stFocusEn .word").forEach(function (el) { el.removeAttribute("data-active"); });
      if (typeof onDone === "function") onDone();
      else onSegmentEnded();
    };
    u.onerror = function () {
      state.playing = false;
      renderPlayButton();
    };
    state.ttsUtterance = u;
    state.playing = true;
    renderPlayButton();
    window.speechSynthesis.speak(u);
  }

  function togglePlayPause() {
    if (state.playing || state.inEcho) {
      pauseAll();
    } else {
      playCurrentSegment(false);
    }
  }

  function goToSegment(idx, autoPlay) {
    if (!state.clip || !state.clip.segments.length) return;
    var clamped = Math.max(0, Math.min(state.clip.segments.length - 1, idx));
    pauseAll();
    stopRecording();
    state.segIdx = clamped;
    state.activeWordIdx = -1;
    closePopover();
    renderFocus();
    renderRecordBar();
    renderTranscriptActive();
    if (autoPlay) playCurrentSegment(false);
  }

  // ---- Client-side MediaRecorder & Compare -----------------------------------

  function clearRecordings() {
    Object.keys(state.recordings).forEach(function (k) {
      try { URL.revokeObjectURL(state.recordings[k].url); } catch (e) {}
    });
    state.recordings = {};
  }

  function stopMicTracks() {
    if (state.recStream) {
      state.recStream.getTracks().forEach(function (t) { try { t.stop(); } catch (e) {} });
      state.recStream = null;
      state.needsAudioRecover = true;
    }
  }

  function stopRecording() {
    state.recGen += 1;
    var rec = state.mediaRecorder;
    if (rec && rec.state !== "inactive") {
      try { rec.stop(); } catch (e) {}
      setTimeout(function () {
        if (state.recStream) stopMicTracks();
      }, 600);
    } else {
      stopMicTracks();
    }
  }

  function requestMicStream() {
    var preferred = { audio: { echoCancellation: false, noiseSuppression: true, autoGainControl: true } };
    return navigator.mediaDevices.getUserMedia(preferred).catch(function (err) {
      if (err && (err.name === "OverconstrainedError" || err.name === "TypeError")) {
        return navigator.mediaDevices.getUserMedia({ audio: true });
      }
      throw err;
    });
  }

  function toggleRecord() {
    if (state.mediaRecorder && state.mediaRecorder.state === "recording") {
      stopRecording();
      return;
    }
    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia || !window.MediaRecorder) {
      toast("Audio recording isn't supported in this browser.", 4000);
      return;
    }
    // Pause video before opening mic to avoid iOS Safari/PWA audio ducking!
    pauseAll();
    var targetIdx = state.segIdx;
    var gen = ++state.recGen;
    requestMicStream().then(function (stream) {
      if (gen !== state.recGen) {
        stream.getTracks().forEach(function (t) { try { t.stop(); } catch (e) {} });
        state.needsAudioRecover = true;
        return;
      }
      state.recStream = stream;
      state.recChunks = [];
      state.recSegIdx = targetIdx;
      var rec;
      try { rec = new MediaRecorder(stream); } catch (e) { stopMicTracks(); throw e; }
      state.mediaRecorder = rec;
      rec.ondataavailable = function (ev) {
        if (ev.data && ev.data.size > 0) state.recChunks.push(ev.data);
      };
      rec.onstop = function () {
        stopMicTracks();
        var blob = new Blob(state.recChunks, { type: rec.mimeType || "audio/webm" });
        if (state.recordings[targetIdx]) {
          try { URL.revokeObjectURL(state.recordings[targetIdx].url); } catch (e) {}
        }
        state.recordings[targetIdx] = { blob: blob, url: URL.createObjectURL(blob) };
        state.mediaRecorder = null;
        state.reps += 1;
        markPracticed(targetIdx);
        renderStats();
        renderRecordBar();
        toast("Recorded! Tap 'Compare' to hear Native → Mine.");
      };
      rec.start();
      renderRecordBar();
    }).catch(function (e) {
      if (gen !== state.recGen) return;
      toast("Microphone access denied: " + e.message, 4000);
      stopMicTracks();
      renderRecordBar();
    });
  }

  function playMyRecording(onDone) {
    var rec = state.recordings[state.segIdx];
    if (!rec) return;
    stopPlaybackAudio();
    var audio = new Audio(rec.url);
    state.playbackAudio = audio;
    audio.onended = function () {
      state.playbackAudio = null;
      if (typeof onDone === "function") onDone();
    };
    audio.onerror = function () {
      state.playbackAudio = null;
      toast("Couldn't play recording.");
    };
    audio.play().catch(function (e) { toast("Playback blocked: " + e.message); });
  }

  function compareNativeAndMine() {
    var seg = currentSeg();
    var rec = state.recordings[state.segIdx];
    if (!seg || !rec) return;
    pauseAll();
    state.compareAbort = false;

    if (useTTSPlayback()) {
      playTTS(seg, function () {
        if (state.compareAbort) return;
        state.compareTimer = setTimeout(function () { if (!state.compareAbort) playMyRecording(); }, 300);
      });
      return;
    }
    if (!state.ytReady || !state.ytPlayer) {
      playMyRecording();
      return;
    }
    var fired = false;
    function afterNative() {
      if (fired || state.compareAbort) return;
      fired = true;
      clearTimeout(state.compareTimer);
      state.compareTimer = setTimeout(function () {
        if (!state.compareAbort) playMyRecording();
      }, 250);
    }
    var durMs = Math.max(800, Math.round(((seg.end - seg.start) / state.speed) * 1000));
    playYouTubeSegment(seg.start, seg.end, afterNative);
    // Safety fallback if YouTube stalls or stops short without crossing seg.end.
    state.compareTimer = setTimeout(function () {
      if (fired || state.compareAbort) return;
      pauseYouTubeOnly();
      afterNative();
    }, durMs + 2500);
  }

  // ---- Word Dictionary Popover & Quick-Add to Anki ---------------------------

  function closePopover() {
    $("stWordPopover").hidden = true;
    state.popoverWord = "";
    state.popoverIpa = "";
  }

  function openWordPopover(rawWord) {
    var cleaned = String(rawWord || "").trim().replace(/^[^A-Za-z]+|[^A-Za-z'-]+$/g, "");
    if (!cleaned || cleaned.length < 2) return;
    state.popoverWord = cleaned;
    state.popoverIpa = "";
    $("stWpWord").textContent = cleaned;
    $("stWpIpa").textContent = "Looking up…";
    $("stWpDef").textContent = "";
    $("stWpMeaning").value = "";
    $("stWpSaveBtn").disabled = false;
    $("stWpSaveBtn").textContent = "➕ Save to Anki";
    $("stWordPopover").hidden = false;

    api("GET", "/api/dict?word=" + encodeURIComponent(cleaned)).then(function (d) {
      if (state.popoverWord !== cleaned) return;
      state.popoverIpa = d.ipa || "";
      $("stWpIpa").textContent = [d.pos, d.ipa].filter(Boolean).join(" · ") || "";
      $("stWpDef").textContent = d.definition || "No dictionary entry found — enter your own meaning below.";
      if (!$("stWpMeaning").value && d.definition) $("stWpMeaning").value = d.definition;
    }).catch(function () {
      if (state.popoverWord !== cleaned) return;
      $("stWpIpa").textContent = "";
      $("stWpDef").textContent = "Offline or lookup unavailable — enter a meaning below.";
    });
  }

  function saveWordToAnki() {
    var word = state.popoverWord;
    if (!word) return;
    var meaning = $("stWpMeaning").value.trim() || word;
    var seg = currentSeg();
    var btn = $("stWpSaveBtn");
    btn.disabled = true;
    btn.textContent = "Saving…";
    api("POST", "/api/anki/quick-add", {
      word: word,
      ipa: state.popoverIpa,
      meaning: meaning,
      example: seg ? seg.text : "",
      notes: state.clip ? ("From: " + state.clip.title) : "",
      deck: "From Shadowing",
      tags: ["shadowing"]
    }).then(function () {
      state.savedWords.push(word);
      btn.textContent = "✓ Saved!";
      toast("Saved '" + word + "' to Anki (From Shadowing).");
      setTimeout(closePopover, 900);
    }).catch(function (e) {
      btn.disabled = false;
      btn.textContent = "➕ Save to Anki";
      toast(e.message, 4000);
    });
  }

  // ---- Library & Clip Loading ------------------------------------------------

  function loadLibraries() {
    return Promise.all([
      api("GET", "/api/shadowing/curated"),
      api("GET", "/api/shadowing/clips")
    ]).then(function (res) {
      state.curated = res[0] || [];
      state.myClips = res[1] || [];
      renderLibrary();
    }).catch(function (e) {
      $("stLibGrid").textContent = "Couldn't load library: " + e.message;
    });
  }

  function openClip(clipObj) {
    pauseAll();
    stopRecording();
    clearRecordings();
    state.clip = clipObj;
    state.segIdx = 0;
    state.practiced = {};
    state.reps = 0;
    state.savedWords = [];
    state.activeWordIdx = -1;
    closePopover();
    $("stFinishPanel").hidden = true;
    $("stStage").hidden = false;
    $("stStageTitle").textContent = clipObj.title || "Shadowing Clip";
    var meta = [clipObj.channel, clipObj.level, clipObj.accent, (clipObj.segments || []).length + " sentences"].filter(Boolean);
    $("stStageSub").textContent = meta.join(" · ");

    if (clipObj.sourceType === "youtube" && clipObj.youtubeId) {
      $("stTtsBanner").hidden = true;
      mountYT(clipObj.youtubeId);
    } else {
      destroyYT();
      $("stYtWrap").hidden = true;
      $("stTtsBanner").hidden = false;
      $("stTtsLabel").textContent = clipObj.sourceType === "tts"
        ? "Offline TTS Drill — plays smoothly using your device voice."
        : "Custom text clip — reads aloud using your device voice.";
    }

    renderFocus();
    renderRecordBar();
    renderTranscript();
    renderStats();
    renderLibrary();
    $("stStage").scrollIntoView({ behavior: "smooth", block: "start" });
  }

  function fetchAndOpenClip(id) {
    toast("Loading clip…", 1800);
    api("GET", "/api/shadowing/clips/" + encodeURIComponent(id))
      .then(function (clip) { openClip(clip); })
      .catch(function (e) {
        toast(e.message, 4500);
        // If a curated YouTube clip couldn't auto-fetch captions, open paste fallback
        openPasteFallback(e.message);
      });
  }

  function openPasteFallback(notice, prefillUrl, prefillTitle) {
    $("stPastePanel").hidden = false;
    if (notice) {
      $("stPasteNotice").textContent = notice;
      $("stPasteNotice").hidden = false;
    } else {
      $("stPasteNotice").hidden = true;
    }
    if (prefillUrl) $("stUrlInput").value = prefillUrl;
    if (prefillTitle) $("stPasteTitle").value = prefillTitle;
    $("stPasteSubs").focus();
  }

  function importFromUrl() {
    var url = $("stUrlInput").value.trim();
    if (!url) { toast("Paste a YouTube link first."); return; }
    var btn = $("stLoadUrlBtn");
    btn.disabled = true;
    btn.textContent = "Loading…";
    fetch("/api/shadowing/import", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ url: url })
    }).then(function (res) {
      return res.json().then(function (data) { return { ok: res.ok, status: res.status, data: data }; });
    }).then(function (r) {
      if (r.ok) {
        toast("Clip imported!");
        openClip(r.data);
        loadLibraries();
      } else if (r.data && r.data.needsSubtitles) {
        openPasteFallback(r.data.error, r.data.url || url, r.data.title || "");
      } else {
        toast((r.data && r.data.error) || "Import failed.", 4000);
      }
    }).catch(function (e) {
      toast("Network error: " + e.message, 4000);
    }).then(function () {
      btn.disabled = false;
      btn.textContent = "Load clip";
    });
  }

  function importFromPaste() {
    var raw = $("stPasteSubs").value.trim();
    if (!raw) { toast("Paste SRT, VTT, JSON3, or plain text first."); return; }
    var btn = $("stPasteImportBtn");
    btn.disabled = true;
    btn.textContent = "Parsing…";
    api("POST", "/api/shadowing/import", {
      url: $("stUrlInput").value.trim(),
      title: $("stPasteTitle").value.trim(),
      rawSubtitles: raw,
      level: $("stPasteLevel").value || "Medium"
    }).then(function (clip) {
      $("stPasteSubs").value = "";
      $("stPasteTitle").value = "";
      $("stPastePanel").hidden = true;
      toast("Clip saved (" + clip.segments.length + " sentences)!");
      openClip(clip);
      loadLibraries();
    }).catch(function (e) {
      toast(e.message, 4000);
    }).then(function () {
      btn.disabled = false;
      btn.textContent = "Import & open";
    });
  }

  // ---- Rendering -------------------------------------------------------------

  function renderLibrary() {
    var grid = $("stLibGrid");
    grid.innerHTML = "";
    var list = state.libTab === "curated" ? state.curated : state.myClips;
    if (state.levelFilter !== "All") {
      list = list.filter(function (c) { return c.level === state.levelFilter; });
    }
    if (!list.length) {
      var empty = document.createElement("div");
      empty.className = "empty";
      empty.style.gridColumn = "1 / -1";
      empty.textContent = state.libTab === "mine"
        ? "No saved clips yet. Paste a YouTube link above or open a curated clip!"
        : "No clips match this level filter.";
      grid.appendChild(empty);
      return;
    }
    list.forEach(function (item) {
      var card = document.createElement("div");
      card.className = "lib-item";
      if (state.clip && String(state.clip.id) === String(item.id)) card.setAttribute("data-active", "1");

      var title = document.createElement("div");
      title.className = "lib-item-title";
      title.textContent = item.title;

      var meta = document.createElement("div");
      meta.className = "lib-item-meta";
      var badge = document.createElement("span");
      badge.className = "tag";
      badge.textContent = item.level;
      meta.appendChild(badge);
      if (item.sourceType === "tts") {
        var tb = document.createElement("span");
        tb.className = "tag tts";
        tb.textContent = "Offline TTS";
        meta.appendChild(tb);
      } else if (item.cached) {
        var cb = document.createElement("span");
        cb.className = "tag cached";
        cb.textContent = "Cached";
        meta.appendChild(cb);
      }
      var info = document.createElement("span");
      var parts = [item.accent, item.durationLabel || (item.segmentCount ? item.segmentCount + " sent." : "")].filter(Boolean);
      info.textContent = parts.join(" · ");
      meta.appendChild(info);

      var foot = document.createElement("div");
      foot.className = "lib-item-foot";
      var openBtn = document.createElement("button");
      openBtn.type = "button";
      openBtn.className = "btn primary small";
      openBtn.textContent = "Practice";
      openBtn.addEventListener("click", function () { fetchAndOpenClip(item.id); });
      foot.appendChild(openBtn);

      if (state.libTab === "mine") {
        var delBtn = document.createElement("button");
        delBtn.type = "button";
        delBtn.className = "btn small danger";
        delBtn.textContent = "Delete";
        Hub.armed(delBtn, "Delete?", function () {
          api("DELETE", "/api/shadowing/clips/" + item.id).then(function () {
            toast("Clip deleted.");
            loadLibraries();
          }).catch(function (e) { toast(e.message); });
        });
        foot.appendChild(delBtn);
      }

      card.appendChild(title);
      card.appendChild(meta);
      card.appendChild(foot);
      grid.appendChild(card);
    });
  }

  function renderFocus() {
    var seg = currentSeg();
    if (!seg) return;
    $("stFocusIndex").textContent = "Sentence " + (state.segIdx + 1) + " / " + state.clip.segments.length +
      (seg.start !== null ? " · " + fmtTime(seg.start) : "");

    var enBox = $("stFocusEn");
    enBox.innerHTML = "";
    enBox.className = "focus-en" + (state.blind ? " blind" : "");
    var tokens = (seg.words && seg.words.length) ? seg.words.map(function (w) { return w.w; }) : seg.text.split(/\s+/);
    tokens.forEach(function (tok, i) {
      var sp = document.createElement("span");
      sp.className = "word";
      sp.textContent = tok;
      if (i === state.activeWordIdx) sp.setAttribute("data-active", "1");
      sp.addEventListener("click", function (ev) {
        if (state.blind) {
          state.blind = false;
          renderFocus();
          return;
        }
        ev.stopPropagation();
        openWordPopover(tok);
      });
      enBox.appendChild(sp);
      enBox.appendChild(document.createTextNode(" "));
    });

    var viBox = $("stFocusVi");
    viBox.hidden = !state.showVi || !seg.vi;
    viBox.className = "focus-vi" + (state.blind ? " blind" : "");
    viBox.textContent = seg.vi || "";

    $("stKaraokeToggle").setAttribute("aria-pressed", state.karaoke ? "true" : "false");
    $("stViToggle").setAttribute("aria-pressed", state.showVi ? "true" : "false");
    $("stBlindToggle").setAttribute("aria-pressed", state.blind ? "true" : "false");
    var asBtn = $("stAutoScrollToggle");
    if (asBtn) asBtn.setAttribute("aria-pressed", state.autoScroll ? "true" : "false");
    var tc = $("stTranscriptCount");
    if (tc) tc.textContent = (state.segIdx + 1) + "/" + state.clip.segments.length;
    $("stEchoToggle").classList.toggle("active", state.echoMode);
    renderEchoRatio();
    $("stLoopToggle").classList.toggle("active", state.loopOne);
    $("stPrevBtn").disabled = state.segIdx <= 0;
    $("stNextBtn").disabled = state.segIdx >= state.clip.segments.length - 1;
    renderPlayButton();
  }

  function renderPlayButton() {
    var btn = $("stPlayBtn");
    if (!btn) return;
    if (state.inEcho) btn.textContent = "⏸ Pause echo";
    else if (state.playing) btn.textContent = "⏸ Pause";
    else btn.textContent = "▶ Play";
  }

  function renderRecordBar() {
    var recBtn = $("stRecBtn");
    var isRec = state.mediaRecorder && state.mediaRecorder.state === "recording";
    recBtn.textContent = isRec ? "⏹ Stop rec" : "🎙️ Record";
    recBtn.classList.toggle("rec-on", isRec);
    var hasRec = !!state.recordings[state.segIdx];
    $("stPlayMineBtn").disabled = !hasRec || isRec;
    $("stCompareBtn").disabled = !hasRec || isRec;
  }

  function renderTranscript() {
    var box = $("stTranscript");
    box.innerHTML = "";
    if (!state.clip || !state.clip.segments.length) return;
    state.clip.segments.forEach(function (seg, i) {
      var row = document.createElement("div");
      row.className = "tr-row";
      row.setAttribute("data-idx", String(i));
      if (i === state.segIdx) row.setAttribute("data-active", "1");

      var t = document.createElement("div");
      t.className = "tr-time";
      t.textContent = seg.start !== null ? fmtTime(seg.start) : ("#" + (i + 1));

      var body = document.createElement("div");
      body.className = "tr-body";
      var en = document.createElement("div");
      en.className = "tr-en";
      en.textContent = seg.text;
      body.appendChild(en);
      if (seg.vi && state.showVi) {
        var vi = document.createElement("div");
        vi.className = "tr-vi";
        vi.textContent = seg.vi;
        body.appendChild(vi);
      }

      var chk = document.createElement("div");
      chk.className = "tr-check";
      chk.textContent = state.practiced[i] ? "✓" : "";

      row.appendChild(t);
      row.appendChild(body);
      row.appendChild(chk);
      row.addEventListener("click", function () { goToSegment(i, true); });
      box.appendChild(row);
    });
  }

  function renderTranscriptActive() {
    var box = $("stTranscript");
    document.querySelectorAll(".tr-row").forEach(function (row) {
      var idx = Number(row.getAttribute("data-idx"));
      if (idx === state.segIdx) {
        row.setAttribute("data-active", "1");
        if (box && state.autoScroll) {
          var target = row.offsetTop - box.clientHeight / 2 + row.offsetHeight / 2;
          box.scrollTo({ top: Math.max(0, target), behavior: "smooth" });
        }
      } else {
        row.removeAttribute("data-active");
      }
    });
  }

  function renderStats() {
    var done = Object.keys(state.practiced).length;
    var total = state.clip ? state.clip.segments.length : 0;
    $("stStatPracticed").textContent = done + "/" + total;
    $("stStatReps").textContent = String(state.reps);
  }

  function renderSpeeds() {
    var row = $("stSpeedRow");
    row.innerHTML = "";
    SPEEDS.forEach(function (sp) {
      var b = document.createElement("button");
      b.type = "button";
      b.className = "speed-btn";
      b.textContent = sp + "×";
      b.setAttribute("aria-pressed", sp === state.speed ? "true" : "false");
      b.addEventListener("click", function () {
        state.speed = sp;
        if (state.ytReady && state.ytPlayer && typeof state.ytPlayer.setPlaybackRate === "function") {
          try { state.ytPlayer.setPlaybackRate(sp); } catch (e) {}
        }
        renderSpeeds();
      });
      row.appendChild(b);
    });
  }

  // ---- Finish & Auto-Log to Existing /api/sessions ---------------------------

  function openFinishPanel() {
    if (!state.clip) return;
    $("stFinishPanel").hidden = false;
    $("stFinishReps").value = String(Math.max(1, state.reps || Object.keys(state.practiced).length || 1));
    var notes = [];
    var doneCount = Object.keys(state.practiced).length;
    notes.push("Studio session: " + doneCount + "/" + state.clip.segments.length + " sentences practiced.");
    if (state.savedWords.length) notes.push("Saved words: " + state.savedWords.join(", "));
    $("stFinishNotes").value = notes.join("\n");
    setFinishConf(state.finishConf);
    $("stFinishPanel").scrollIntoView({ behavior: "smooth", block: "nearest" });
  }

  function setFinishConf(val) {
    state.finishConf = val;
    document.querySelectorAll(".st-conf-btn").forEach(function (b) {
      b.setAttribute("aria-pressed", Number(b.getAttribute("data-val")) === val ? "true" : "false");
    });
  }

  function submitFinishLog() {
    if (!state.clip) return;
    var btn = $("stFinishSubmitBtn");
    btn.disabled = true;
    btn.textContent = "Logging…";
    var payload = {
      date: Hub.todayISO(),
      loggedAt: new Date().toISOString(),
      clipTitle: state.clip.title || "Shadowing Studio Clip",
      clipUrl: state.clip.url || "",
      reps: Math.max(1, Number($("stFinishReps").value) || 1),
      confidence: state.finishConf,
      notes: $("stFinishNotes").value.trim()
    };
    api("POST", "/api/sessions", payload).then(function () {
      toast("Session logged! Streak updated.");
      $("stFinishPanel").hidden = true;
      if (typeof window.ShadowingTrackerRefresh === "function") window.ShadowingTrackerRefresh();
    }).catch(function (e) {
      toast("Couldn't log session: " + e.message, 4000);
    }).then(function () {
      btn.disabled = false;
      btn.textContent = "Save to Streak Log";
    });
  }

  // ---- Init & Events ---------------------------------------------------------

  function bindEvents() {
    // Page tabs: Studio vs Manual Log
    document.querySelectorAll(".subtabs button").forEach(function (b) {
      b.addEventListener("click", function () {
        var view = b.getAttribute("data-view");
        document.querySelectorAll(".subtabs button").forEach(function (x) {
          x.setAttribute("aria-selected", x === b ? "true" : "false");
        });
        $("view-studio").hidden = view !== "studio";
        $("view-manual").hidden = view !== "manual";
        if (view !== "studio") pauseAll();
      });
    });

    $("stLoadUrlBtn").addEventListener("click", importFromUrl);
    $("stUrlInput").addEventListener("keydown", function (e) {
      if (e.key === "Enter") { e.preventDefault(); importFromUrl(); }
    });
    $("stPasteToggleBtn").addEventListener("click", function () {
      $("stPastePanel").hidden = !$("stPastePanel").hidden;
    });
    $("stPasteImportBtn").addEventListener("click", importFromPaste);
    $("stPasteFile").addEventListener("change", function (ev) {
      var file = ev.target.files && ev.target.files[0];
      if (!file) return;
      var reader = new FileReader();
      reader.onload = function () {
        $("stPasteSubs").value = String(reader.result || "");
        if (!$("stPasteTitle").value) $("stPasteTitle").value = file.name.replace(/\.(srt|vtt|json3|json|txt)$/i, "");
      };
      reader.readAsText(file);
    });

    // Library tabs & filters
    document.querySelectorAll(".lib-tab-btn").forEach(function (b) {
      b.addEventListener("click", function () {
        state.libTab = b.getAttribute("data-tab");
        document.querySelectorAll(".lib-tab-btn").forEach(function (x) {
          x.setAttribute("aria-pressed", x === b ? "true" : "false");
        });
        renderLibrary();
      });
    });
    document.querySelectorAll(".lvl-filter-btn").forEach(function (b) {
      b.addEventListener("click", function () {
        state.levelFilter = b.getAttribute("data-level");
        document.querySelectorAll(".lvl-filter-btn").forEach(function (x) {
          x.setAttribute("aria-pressed", x === b ? "true" : "false");
        });
        renderLibrary();
      });
    });

    // Controls
    $("stPrevBtn").addEventListener("click", function () { goToSegment(state.segIdx - 1, true); });
    $("stNextBtn").addEventListener("click", function () { goToSegment(state.segIdx + 1, true); });
    $("stPlayBtn").addEventListener("click", togglePlayPause);
    $("stRepeatBtn").addEventListener("click", function () { playCurrentSegment(true); });
    $("stAutoScrollToggle").addEventListener("click", function () {
      state.autoScroll = !state.autoScroll;
      try { localStorage.setItem(AUTOSCROLL_KEY, state.autoScroll ? "1" : "0"); } catch (e) {}
      this.setAttribute("aria-pressed", state.autoScroll ? "true" : "false");
      if (state.autoScroll) renderTranscriptActive();
    });
    $("stKaraokeToggle").addEventListener("click", function () {
      state.karaoke = !state.karaoke;
      try { localStorage.setItem(KARAOKE_KEY, state.karaoke ? "1" : "0"); } catch (e) {}
      if (!state.karaoke) clearWordHighlight();
      renderFocus();
    });
    $("stViToggle").addEventListener("click", function () {
      state.showVi = !state.showVi;
      renderFocus();
      renderTranscript();
    });
    $("stBlindToggle").addEventListener("click", function () {
      state.blind = !state.blind;
      renderFocus();
    });
    $("stEchoToggle").addEventListener("click", function () {
      state.echoMode = !state.echoMode;
      if (!state.echoMode) stopEcho();
      renderFocus();
      renderEchoRatio();
    });
    function adjustEchoRatio(delta) {
      var next = Math.max(ECHO_MIN, Math.min(ECHO_MAX, Math.round((state.echoRatio + delta) / ECHO_STEP) * ECHO_STEP));
      if (next === state.echoRatio) return;
      state.echoRatio = next;
      try { localStorage.setItem(ECHO_RATIO_KEY, String(next)); } catch (e) {}
      renderEchoRatio();
    }
    $("stEchoDown").addEventListener("click", function () { adjustEchoRatio(-ECHO_STEP); });
    $("stEchoUp").addEventListener("click", function () { adjustEchoRatio(ECHO_STEP); });
    $("stLoopToggle").addEventListener("click", function () {
      state.loopOne = !state.loopOne;
      renderFocus();
    });
    $("stAddRepBtn").addEventListener("click", function () {
      state.reps += 1;
      renderStats();
    });

    // Record & Compare
    $("stRecBtn").addEventListener("click", toggleRecord);
    $("stPlayMineBtn").addEventListener("click", function () { playMyRecording(); });
    $("stCompareBtn").addEventListener("click", compareNativeAndMine);

    // Popover
    $("stWpCloseBtn").addEventListener("click", closePopover);
    $("stWpSaveBtn").addEventListener("click", saveWordToAnki);

    // Finish log panel
    $("stFinishBtn").addEventListener("click", openFinishPanel);
    $("stFinishCancelBtn").addEventListener("click", function () { $("stFinishPanel").hidden = true; });
    $("stFinishSubmitBtn").addEventListener("click", submitFinishLog);
    document.querySelectorAll(".st-conf-btn").forEach(function (b) {
      b.addEventListener("click", function () { setFinishConf(Number(b.getAttribute("data-val"))); });
    });

    // Keyboard shortcuts (desktop)
    document.addEventListener("keydown", function (e) {
      if ($("view-studio").hidden || !state.clip) return;
      var tag = (e.target.tagName || "").toUpperCase();
      if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT" || e.ctrlKey || e.metaKey || e.altKey) return;
      if (e.key === " ") { e.preventDefault(); togglePlayPause(); }
      else if (e.key === "r" || e.key === "R") { e.preventDefault(); playCurrentSegment(true); }
      else if (e.key === "ArrowLeft") { e.preventDefault(); goToSegment(state.segIdx - 1, true); }
      else if (e.key === "ArrowRight") { e.preventDefault(); goToSegment(state.segIdx + 1, true); }
      else if (e.key === "v" || e.key === "V") { state.showVi = !state.showVi; renderFocus(); renderTranscript(); }
      else if (e.key === "m" || e.key === "M") { toggleRecord(); }
    });
  }

  function init() {
    if (!$("view-studio")) return;
    renderSpeeds();
    renderEchoRatio();
    bindEvents();
    loadLibraries();
  }

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init);
  else init();
})();
