(() => {
  'use strict';

  function initialize() {
    const byId = (id) => document.getElementById(id);
    const viewport = byId('viewport');
    const deck = byId('deck');
    if (!viewport || !deck) return;

    const prev = byId('prev');
    const next = byId('next');
    const restart = byId('restart');
    const play = byId('play');
    const fullscreen = byId('fullscreen');
    const position = byId('position');
    const stepPosition = byId('step-position');
    const progress = byId('progress');
    const announce = byId('announce');
    const motionPreference = window.matchMedia('(prefers-reduced-motion: reduce)');
    const rangeSelector = '[data-from], [data-until]';
    const mapRadioSelector = 'input[type="radio"][data-map-x][data-map-y]';
    const phaseButtonSelector = '.phase-tabs button[data-go-step]';

    function phaseNumber(value, fallback) {
      const number = Number(value);
      return value !== undefined && Number.isInteger(number) && number >= 0 ? number : fallback;
    }

    function milliseconds(value) {
      const number = Number(value);
      return Number.isFinite(number) && number > 0 ? number : 0;
    }

    const slides = [...deck.querySelectorAll(':scope > section.slide')].map((element, index) => {
      const count = Math.max(1, phaseNumber(element.dataset.stepCount, 1));
      const title = element.dataset.title || element.querySelector('h1,h2')?.textContent.trim()
        || `Слайд ${index + 1}`;
      const parts = [...element.querySelectorAll(rangeSelector)].map((node) => {
        if (node.dataset.revealDelay !== undefined) {
          node.style.setProperty('--reveal-delay', `${milliseconds(node.dataset.revealDelay)}ms`);
        }
        return {
          node,
          from: phaseNumber(node.dataset.from, 0),
          until: phaseNumber(node.dataset.until, count - 1),
          hold: milliseconds(node.dataset.holdMs),
        };
      });
      const tabs = [...element.querySelectorAll(phaseButtonSelector)];
      const focusRows = [...element.querySelectorAll('[data-focus-phase]')];
      return { element, title, count, parts, tabs, focusRows };
    });
    if (!slides.length) return;

    let slideIndex = -1;
    let step = 0;
    let playback;
    let expectedHash;
    if (progress) progress.max = slides.length;

    function updateSlide(slide, current, previous, replay) {
      const { element, parts, tabs, focusRows } = slide;
      const previouslyVisible = new Set();
      if (current && previous) {
        for (const { node } of parts) {
          if (!node.closest('.phase-off')) previouslyVisible.add(node);
        }
      }

      element.hidden = !current;
      element.classList.toggle('is-current', current);
      if (current) element.setAttribute('aria-current', 'true');
      else element.removeAttribute('aria-current');
      element.dataset.currentStep = current ? String(step) : '0';

      for (const { node, from, until } of parts) {
        const visible = current && from <= step && step <= until;
        node.classList.toggle('phase-off', !visible);
        node.classList.remove('phase-entering');
        node.setAttribute('aria-hidden', String(!visible));
        node.inert = !visible;
      }

      if (current && replay) {
        for (const answer of element.querySelectorAll('details.question-answer[open]')) {
          answer.open = false;
        }
      }

      if (current && !motionPreference.matches) {
        const entering = parts
          .map(({ node }) => node)
          .filter((node) => !node.closest('.phase-off') && (replay || !previouslyVisible.has(node)));
        if (entering.length) {
          // Commit the class removal so replay restarts the same CSS animation.
          void element.offsetWidth;
          for (const node of entering) node.classList.add('phase-entering');
        }
      }

      for (const tab of tabs) {
        if (current && Number(tab.dataset.goStep) === step) tab.setAttribute('aria-current', 'step');
        else tab.removeAttribute('aria-current');
      }
      for (const row of focusRows) {
        row.classList.toggle('phase-focused', current && Number(row.dataset.focusPhase) === step);
      }
    }

    function writeLocation() {
      const hash = `#${slideIndex + 1}${step ? `.${step}` : ''}`;
      if (window.location.hash === hash) return;
      try {
        window.history.replaceState(window.history.state, '', hash);
      } catch {
        expectedHash = hash;
        window.location.replace(hash);
      }
    }

    function show(index, phase, { replay = false, writeHash = true, automatic = false } = {}) {
      if (!automatic) stopPlayback();
      const active = slides[index];
      if (!active) return;

      const previousSlideIndex = slideIndex;
      const target = Math.min(active.count - 1, phaseNumber(phase, 0));
      const changedSlide = index !== previousSlideIndex;
      if (!changedSlide && step === target && !replay) return;

      slideIndex = index;
      step = target;
      if (previousSlideIndex < 0) {
        for (const [i, slide] of slides.entries()) updateSlide(slide, i === index, false, replay);
      } else {
        if (changedSlide) updateSlide(slides[previousSlideIndex], false, true, false);
        updateSlide(active, true, !changedSlide, replay);
      }

      if (prev) prev.disabled = index === 0 && step === 0;
      if (next) next.disabled = index === slides.length - 1 && step === active.count - 1;
      if (play) play.hidden = active.count < 2;
      if (position) position.textContent = `${index + 1} / ${slides.length}`;
      const stepLabel = `Шаг ${step + 1} из ${active.count}`;
      if (stepPosition) {
        stepPosition.hidden = active.count < 2;
        stepPosition.textContent = stepLabel;
      }
      if (progress) progress.value = index + 1;
      if (announce) {
        const label = active.tabs.find((tab) => tab.getAttribute('aria-current') === 'step')?.textContent.trim();
        const title = `Слайд ${index + 1} из ${slides.length}. ${active.title}`;
        announce.textContent = active.count > 1 ? `${title}. ${label || stepLabel}` : title;
      }
      if (writeHash) writeLocation();

      active.element.dispatchEvent(new CustomEvent('presentationchange', {
        bubbles: true,
        detail: { slide: index + 1, step, changedSlide, replay },
      }));
    }

    function setPlaying(playing) {
      play?.setAttribute('aria-pressed', String(playing));
      if (play) play.title = playing ? 'Остановить автопоказ' : 'Воспроизвести шаги';
    }

    function stopPlayback() {
      if (playback) window.clearTimeout(playback.timer);
      playback = undefined;
      setPlaying(false);
    }

    function remainingAnimationTime(element) {
      let remaining = 0;
      for (const animation of element.getAnimations?.({ subtree: true }) || []) {
        if (animation.playState !== 'running' && !animation.pending) continue;
        const end = animation.effect?.getComputedTiming().endTime;
        const rate = animation.playbackRate;
        if (!Number.isFinite(end) || !Number.isFinite(rate) || rate <= 0) continue;
        const currentTime = Number(animation.currentTime) || 0;
        remaining = Math.max(remaining, (end - currentTime) / rate);
      }
      return remaining;
    }

    function playbackDelay(slide) {
      const readingTime = step === 0 ? 1400 : 2400;
      if (motionPreference.matches) return readingTime;
      const holds = slide.parts
        .filter(({ node, from }) => from === step && !node.closest('.phase-off'))
        .map(({ hold }) => hold);
      const intro = step === 0 ? milliseconds(slide.element.dataset.introDelay) : 0;
      const motion = remainingAnimationTime(slide.element);
      return Math.max(readingTime, intro, motion + 250, ...holds);
    }

    function schedulePlayback(run) {
      if (playback !== run || slideIndex !== run.slideIndex) return;
      const slide = slides[run.slideIndex];
      run.timer = window.setTimeout(() => {
        if (playback !== run || slideIndex !== run.slideIndex) return;
        if (step === slide.count - 1) {
          stopPlayback();
          return;
        }
        show(run.slideIndex, step + 1, { automatic: true });
        schedulePlayback(run);
      }, playbackDelay(slide));
    }

    function togglePlayback() {
      if (playback) {
        stopPlayback();
        return;
      }
      if (slides[slideIndex].count < 2) return;

      const run = { slideIndex, timer: undefined };
      playback = run;
      setPlaying(true);
      show(slideIndex, 0, { automatic: true, replay: true });
      schedulePlayback(run);
    }

    function advance(direction) {
      const active = slides[slideIndex];
      const target = step + direction;
      if (target >= 0 && target < active.count) {
        show(slideIndex, target);
        return;
      }
      const index = slideIndex + direction;
      const destination = slides[index];
      if (destination) show(index, direction < 0 ? destination.count - 1 : 0);
      else stopPlayback();
    }

    function readHash() {
      const hash = window.location.hash;
      if (expectedHash) {
        const isLocalChange = hash === expectedHash;
        expectedHash = undefined;
        if (isLocalChange) return;
      }
      const address = /^#(\d+)(?:\.(\d+))?$/.exec(hash);
      const index = address ? Math.min(slides.length - 1, Math.max(0, Number(address[1]) - 1)) : 0;
      show(index, Number(address?.[2]) || 0, { writeHash: false });
    }

    function fit() {
      const scale = Math.min(viewport.clientWidth / 1280, viewport.clientHeight / 720);
      if (scale > 0) deck.style.setProperty('--deck-scale', String(scale));
    }

    function setMotionPreference() {
      document.documentElement.classList.toggle('reduce-motion', motionPreference.matches);
      if (!motionPreference.matches) return;
      for (const node of deck.querySelectorAll('.phase-entering')) node.classList.remove('phase-entering');
      if (playback) {
        window.clearTimeout(playback.timer);
        schedulePlayback(playback);
      }
    }

    async function toggleFullscreen() {
      try {
        if (document.fullscreenElement) await document.exitFullscreen();
        else await document.documentElement.requestFullscreen();
      } catch {
        if (announce) announce.textContent = 'Полноэкранный режим недоступен в этом браузере.';
      }
    }

    function updateMap(map, radio) {
      const point = map.querySelector('[data-map-point]');
      if (!radio || !point) return;
      const x = Number(radio.dataset.mapX);
      const y = Number(radio.dataset.mapY);
      if (!Number.isFinite(x) || !Number.isFinite(y)) return;

      const percentage = (number) => `${Math.min(100, Math.max(0, number))}%`;
      point.style.setProperty('--map-x', percentage(x));
      point.style.setProperty('--map-y', percentage(y));

      const label = radio.dataset.mapLabel || '';
      const pointLabel = point.querySelector('[data-map-point-label]');
      const caption = map.querySelector('[data-map-caption]');
      if (pointLabel) pointLabel.textContent = label;
      if (caption) caption.textContent = radio.dataset.mapDetail || label;
    }

    prev?.addEventListener('click', () => advance(-1));
    next?.addEventListener('click', () => advance(1));
    restart?.addEventListener('click', () => show(slideIndex, 0, { replay: true }));
    play?.addEventListener('click', togglePlayback);
    fullscreen?.addEventListener('click', toggleFullscreen);
    if (fullscreen && !document.fullscreenEnabled) fullscreen.hidden = true;

    deck.addEventListener('click', (event) => {
      const button = event.target.closest?.(phaseButtonSelector);
      if (button && slides[slideIndex].element.contains(button)) show(slideIndex, Number(button.dataset.goStep));
    });

    deck.addEventListener('change', (event) => {
      const radio = event.target;
      if (!radio.matches?.(mapRadioSelector) || !radio.checked) return;
      const map = radio.closest('[data-panel-map]');
      if (!map || !slides[slideIndex].element.contains(map)) return;
      stopPlayback();
      updateMap(map, radio);
    });

    for (const map of deck.querySelectorAll('[data-panel-map]')) {
      const radio = map.querySelector(`${mapRadioSelector}:checked`) || map.querySelector(mapRadioSelector);
      if (radio) {
        radio.checked = true;
        updateMap(map, radio);
      }
    }

    window.addEventListener('hashchange', readHash);
    window.addEventListener('resize', fit);
    if ('ResizeObserver' in window) new ResizeObserver(fit).observe(viewport);
    motionPreference.addEventListener('change', setMotionPreference);
    document.addEventListener('fullscreenchange', () => {
      fullscreen?.setAttribute('aria-pressed', String(Boolean(document.fullscreenElement)));
      fit();
    });

    document.addEventListener('keydown', (event) => {
      if (event.defaultPrevented || event.altKey || event.ctrlKey || event.metaKey) return;
      const target = event.target;
      if (target.closest?.('input,textarea,select') || target.isContentEditable) return;
      switch (event.key.toLowerCase()) {
        case ' ':
          if (target.closest?.('button,a,summary')) return;
          advance(event.shiftKey ? -1 : 1);
          break;
        case 'arrowright':
        case 'pagedown':
          advance(1);
          break;
        case 'arrowleft':
        case 'pageup':
          advance(-1);
          break;
        case 'home':
          show(0, 0);
          break;
        case 'end':
          show(slides.length - 1, slides[slides.length - 1].count - 1);
          break;
        case 'r':
        case 'к':
          if (!event.repeat) show(slideIndex, 0, { replay: true });
          break;
        case 'f':
        case 'а':
          if (!event.repeat) toggleFullscreen();
          break;
        default:
          return;
      }
      if (target.closest?.('.phase-tabs')) {
        slides[slideIndex].element.querySelector('.phase-tabs [aria-current="step"]')?.focus({ preventScroll: true });
      }
      event.preventDefault();
    });

    setMotionPreference();
    readHash();
    fit();
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', initialize, { once: true });
  } else {
    initialize();
  }
})();
