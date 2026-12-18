/* Rino-program | Digital Name Card
 * Progressive enhancement only: the profile card, rating summary, QR code and
 * result table are already in the HTML. This file adds the interactive chart,
 * QR dialog, copy/share actions and service worker registration.
 */
(() => {
  "use strict";

  const doc = document;
  const root = doc.documentElement;
  const SVG_NS = "http://www.w3.org/2000/svg";

  const $ = (selector, scope = doc) => scope.querySelector(selector);
  const $$ = (selector, scope = doc) => Array.from(scope.querySelectorAll(selector));

  /* ---------------------------------------------------------------- Toast */

  const toastEl = $("#toast");
  let toastTimer = 0;

  function showToast(message) {
    if (!toastEl) return;
    toastEl.textContent = message;
    toastEl.classList.add("is-visible");
    window.clearTimeout(toastTimer);
    toastTimer = window.setTimeout(() => toastEl.classList.remove("is-visible"), 2600);
  }

  /* --------------------------------------------------------- QR dialog etc. */

  const dialog = $("#qr-dialog");
  const canonicalUrl =
    (dialog && dialog.dataset.canonicalUrl) ||
    (doc.querySelector('link[rel="canonical"]') || {}).href ||
    "";
  const copyButton = dialog ? $("[data-copy-url]", dialog) : null;
  const copyLabel = copyButton ? $("[data-copy-label]", copyButton) : null;
  let lastQrTrigger = null;
  let copyResetTimer = 0;

  function resetCopyFeedback() {
    window.clearTimeout(copyResetTimer);
    if (copyButton) copyButton.classList.remove("is-copied");
    if (copyLabel) copyLabel.textContent = "URLをコピー";
  }

  function showCopyFeedback() {
    if (!copyButton || !copyLabel) return;
    copyButton.classList.add("is-copied");
    copyLabel.textContent = "コピーしました";
    window.clearTimeout(copyResetTimer);
    copyResetTimer = window.setTimeout(resetCopyFeedback, 2400);
  }

  function showCopyError() {
    if (!copyButton || !copyLabel) return;
    copyButton.classList.remove("is-copied");
    copyLabel.textContent = "コピーできませんでした";
    window.clearTimeout(copyResetTimer);
    copyResetTimer = window.setTimeout(resetCopyFeedback, 2800);
  }

  function openQrDialog(trigger) {
    if (!dialog || typeof dialog.showModal !== "function") return;
    if (dialog.open) return;
    lastQrTrigger = trigger || null;
    dialog.showModal();
    root.classList.add("is-modal-open");
  }

  function closeQrDialog() {
    if (dialog && dialog.open) dialog.close();
  }

  $$("[data-qr-open]").forEach((trigger) => {
    trigger.addEventListener("click", () => openQrDialog(trigger));
  });

  if (dialog) {
    $$("[data-qr-close]", dialog).forEach((button) => {
      button.addEventListener("click", closeQrDialog);
    });

    // Clicking the backdrop (outside the sheet) targets the dialog itself.
    dialog.addEventListener("click", (event) => {
      if (event.target === dialog) closeQrDialog();
    });

    dialog.addEventListener("close", () => {
      root.classList.remove("is-modal-open");
      resetCopyFeedback();
      const trigger = lastQrTrigger;
      lastQrTrigger = null;
      if (trigger && typeof trigger.focus === "function" && doc.contains(trigger)) {
        trigger.focus({ preventScroll: true });
      }
    });
  }

  async function copyText(text) {
    if (!text) return false;

    if (navigator.clipboard && window.isSecureContext) {
      try {
        await navigator.clipboard.writeText(text);
        return true;
      } catch (_error) {
        // Fall through to the legacy path below.
      }
    }

    const previousFocus = doc.activeElement;
    const host = dialog && dialog.open ? dialog : doc.body;
    const area = doc.createElement("textarea");
    area.value = text;
    area.setAttribute("readonly", "");
    area.setAttribute("aria-hidden", "true");
    area.className = "sr-only";
    host.appendChild(area);
    let succeeded = false;
    try {
      area.focus({ preventScroll: true });
      area.select();
      area.setSelectionRange(0, text.length);
      succeeded = doc.execCommand("copy");
    } catch (_error) {
      succeeded = false;
    }
    area.remove();
    if (previousFocus && typeof previousFocus.focus === "function") {
      previousFocus.focus({ preventScroll: true });
    }
    return succeeded;
  }

  async function handleCopy() {
    const copied = await copyText(canonicalUrl);
    if (copied) {
      if (dialog && dialog.open) {
        showCopyFeedback();
      } else {
        showToast("URLをコピーしました");
      }
      return;
    }
    if (dialog && dialog.open) {
      showCopyError();
    } else {
      showToast("コピーできませんでした。URLを長押ししてコピーしてください");
    }
  }

  if (copyButton) copyButton.addEventListener("click", handleCopy);

  $$("[data-share]").forEach((button) => {
    button.addEventListener("click", async () => {
      if (typeof navigator.share === "function") {
        try {
          await navigator.share({
            title: doc.title,
            text: "Rino-program のデジタル名刺",
            url: canonicalUrl,
          });
          return;
        } catch (error) {
          if (error && error.name === "AbortError") return;
          // NotAllowedError / DataError etc. -> copy fallback below.
        }
      }
      await handleCopy();
    });
  });

  /* ------------------------------------------- Landscape cover / dock state */

  const coverEl = $(".cover");
  if (coverEl && "IntersectionObserver" in window) {
    const coverObserver = new IntersectionObserver(
      (entries) => {
        const entry = entries[entries.length - 1];
        const isPast = !entry.isIntersecting && entry.boundingClientRect.bottom <= 1;
        root.classList.toggle("is-past-cover", isPast);
      },
      { threshold: 0 }
    );
    coverObserver.observe(coverEl);
  }

  /* ----------------------------------------------------------------- Chart */

  const chartRoot = $("[data-chart]");
  const snapshot = window.RINO_CARD_ATCODER;

  function initChart() {
    if (!chartRoot) return;

    const history = snapshot && Array.isArray(snapshot.history) ? snapshot.history : [];
    const validHistory = history.filter(
      (item) =>
        item &&
        typeof item.contest === "string" &&
        typeof item.date === "string" &&
        Number.isFinite(item.rating) &&
        Number.isFinite(item.performance) &&
        Number.isFinite(item.diff) &&
        Number.isFinite(item.place)
    );

    if (validHistory.length === 0) {
      const fallback = $(".chart__fallback p", chartRoot);
      if (fallback) fallback.textContent = "グラフデータを読み込めませんでした。下の成績表をご覧ください。";
      return;
    }

    const captionEl = $("[data-chart-caption]");
    const statusEl = $("[data-chart-status]");
    const rangeButtons = $$("[data-range]");
    const barLegend = $(".legend--bar");
    const currentTierFromData =
      snapshot && snapshot.current && typeof snapshot.current.tier === "string"
        ? snapshot.current.tier
        : "";
    const currentTier = currentTierFromData || chartRoot.dataset.tier || "gray";

    const TIER_THRESHOLDS = [
      [2800, "red"],
      [2400, "orange"],
      [2000, "yellow"],
      [1600, "blue"],
      [1200, "cyan"],
      [800, "green"],
      [400, "brown"],
      [0, "gray"],
    ];

    function tierFor(rating) {
      for (const [threshold, key] of TIER_THRESHOLDS) {
        if (rating >= threshold) return key;
      }
      return "gray";
    }

    function formatDate(date) {
      return date.replace(/-/g, ".");
    }

    function formatInt(value) {
      return new Intl.NumberFormat("en-US").format(value);
    }

    function formatSigned(value) {
      if (value === 0) return "±0";
      return (value > 0 ? "+" : "") + String(value);
    }

    function deltaClass(value) {
      if (value > 0) return "is-up";
      if (value < 0) return "is-down";
      return "is-flat";
    }

    function svgEl(name, attributes) {
      const node = doc.createElementNS(SVG_NS, name);
      if (attributes) {
        for (const [key, value] of Object.entries(attributes)) {
          node.setAttribute(key, String(value));
        }
      }
      return node;
    }

    function niceStep(rawRange, targetIntervals) {
      if (!(rawRange > 0)) return 1;
      const rough = rawRange / Math.max(1, targetIntervals);
      const power = Math.pow(10, Math.floor(Math.log10(rough)));
      const fraction = rough / power;
      let nice;
      if (fraction <= 1) nice = 1;
      else if (fraction <= 2) nice = 2;
      else if (fraction <= 2.5) nice = 2.5;
      else if (fraction <= 4) nice = 4;
      else if (fraction <= 5) nice = 5;
      else nice = 10;
      return nice * power;
    }

    function buildTicks(min, max, step) {
      const ticks = [];
      const count = Math.round((max - min) / step);
      for (let index = 0; index <= count; index += 1) {
        ticks.push(Math.round((min + index * step) * 1000) / 1000);
      }
      return ticks;
    }

    const state = {
      range: "recent",
      activeViewIndex: 0,
      svg: null,
      view: [],
      offset: 0,
      width: 0,
      height: 0,
      points: [],
      geometry: null,
      renderedWidth: 0,
    };

    function visibleItems() {
      const view =
        state.range === "recent" ? validHistory.slice(-20) : validHistory.slice();
      const offset = validHistory.length - view.length;
      return { view, offset };
    }

    function buildCaption(item) {
      if (!captionEl) return;
      const main = doc.createElement("span");
      main.className = "chart-caption__main";
      const contest = doc.createElement("strong");
      contest.textContent = item.contest;
      const date = doc.createElement("span");
      date.textContent = formatDate(item.date);
      main.append(contest, date);

      const stats = doc.createElement("span");
      stats.className = "chart-caption__stats";

      const ratingStat = doc.createElement("span");
      ratingStat.append("レート ");
      const ratingStrong = doc.createElement("strong");
      ratingStrong.textContent = String(item.rating);
      ratingStat.append(ratingStrong, " ");
      const delta = doc.createElement("span");
      delta.className = `delta ${deltaClass(item.diff)}`;
      delta.textContent = formatSigned(item.diff);
      ratingStat.append(delta);

      const perfStat = doc.createElement("span");
      perfStat.append("Perf ");
      const perfStrong = doc.createElement("strong");
      perfStrong.textContent = String(item.performance);
      perfStat.append(perfStrong);

      const placeStat = doc.createElement("span");
      placeStat.textContent = `${formatInt(item.place)}位`;

      stats.append(ratingStat, perfStat, placeStat);
      captionEl.replaceChildren(main, stats);
    }

    function describeItem(item) {
      return (
        `${item.contest} ${formatDate(item.date)}、` +
        `レート ${item.rating}、前回比 ${formatSigned(item.diff)}、` +
        `パフォーマンス ${item.performance}、${formatInt(item.place)}位`
      );
    }

    function updateActive(announce) {
      const item = state.view[state.activeViewIndex];
      if (!item || !state.svg || !state.geometry) return;

      const { svg, points, view } = state;
      const point = points[state.activeViewIndex];
      const guide = $(".chart-guide", svg);
      const ring = $(".chart-dot-ring", svg);
      const activeDot = $(".chart-dot-active", svg);

      if (guide) {
        guide.setAttribute("x1", String(point.x));
        guide.setAttribute("x2", String(point.x));
        guide.classList.add("is-visible");
      }
      if (ring) {
        ring.setAttribute("cx", String(point.x));
        ring.setAttribute("cy", String(point.ratingY));
        ring.classList.add("is-visible");
      }
      if (activeDot) {
        activeDot.setAttribute("cx", String(point.x));
        activeDot.setAttribute("cy", String(point.ratingY));
        if (state.activeViewIndex === view.length - 1) {
          activeDot.classList.remove("is-visible");
        } else {
          activeDot.classList.add("is-visible");
        }
      }

      $$(".chart-bar", svg).forEach((bar) => {
        bar.classList.toggle(
          "is-active",
          bar.dataset.barIndex === String(state.activeViewIndex)
        );
      });

      buildCaption(item);

      if (announce && statusEl) {
        statusEl.textContent = describeItem(item);
      }
    }

    function selectFromPointer(event) {
      if (!state.svg || !state.points.length) return;
      const bounds = state.svg.getBoundingClientRect();
      if (!bounds.width) return;
      const localX = ((event.clientX - bounds.left) / bounds.width) * state.width;
      let nearest = state.activeViewIndex;
      let nearestDistance = Infinity;
      state.points.forEach((point, index) => {
        const distance = Math.abs(point.x - localX);
        if (distance < nearestDistance) {
          nearestDistance = distance;
          nearest = index;
        }
      });
      if (nearest !== state.activeViewIndex) {
        state.activeViewIndex = nearest;
        updateActive(false);
      }
    }

    function handleKeydown(event) {
      let next = state.activeViewIndex;
      switch (event.key) {
        case "ArrowLeft":
          next = Math.max(0, state.activeViewIndex - 1);
          break;
        case "ArrowRight":
          next = Math.min(state.view.length - 1, state.activeViewIndex + 1);
          break;
        case "Home":
          next = 0;
          break;
        case "End":
          next = state.view.length - 1;
          break;
        default:
          return;
      }
      event.preventDefault();
      if (next !== state.activeViewIndex) {
        state.activeViewIndex = next;
        updateActive(true);
      }
    }

    function renderChart() {
      const { view, offset } = visibleItems();
      state.view = view;
      state.offset = offset;
      if (state.activeViewIndex > view.length - 1) {
        state.activeViewIndex = view.length - 1;
      }
      if (state.activeViewIndex < 0) state.activeViewIndex = 0;

      const measuredWidth = Math.round(chartRoot.clientWidth || 0);
      const width = measuredWidth >= 220 ? measuredWidth : 300;
      const compact = width < 480;
      const height =
        state.range === "recent" ? (compact ? 300 : 334) : compact ? 236 : 272;
      state.width = width;
      state.height = height;
      state.renderedWidth = measuredWidth;

      const left = compact ? 38 : 44;
      const right = 8;
      const top = 10;
      const bottom = height - 24;
      const plotWidth = width - left - right;
      const bottomLimit = bottom;
      const hasPerf = state.range === "recent";
      const laneGap = 21;
      const totalH = bottomLimit - top;
      const perfMinH = compact ? 42 : 48;
      const perfMaxH = compact ? 58 : 66;
      const perfH = hasPerf
        ? Math.min(perfMaxH, Math.max(perfMinH, Math.round(totalH * 0.19)))
        : 0;
      const ratingTop = top;
      const ratingBottom = hasPerf ? bottomLimit - perfH - laneGap : bottomLimit;
      const perfTop = ratingBottom + laneGap;
      const perfBottom = bottomLimit;

      const ratings = view.map((item) => item.rating);
      const minRating = Math.min(...ratings);
      const maxRating = Math.max(...ratings);
      const ratingStep = niceStep(Math.max(maxRating - minRating, 50), compact ? 3 : 4);
      const ratingPad = (maxRating - minRating) * 0.03 + 2;
      let ratingMin =
        Math.floor((minRating - ratingPad) / ratingStep) * ratingStep;
      let ratingMax =
        Math.ceil((maxRating + ratingPad) / ratingStep) * ratingStep;
      if (minRating >= 0) ratingMin = Math.max(0, ratingMin);
      if (ratingMax <= ratingMin) ratingMax = ratingMin + ratingStep;
      const ratingTicks = buildTicks(ratingMin, ratingMax, ratingStep);

      let perfMin = 0;
      let perfMax = 0;
      let perfTicks = [];
      if (hasPerf) {
        const performances = view.map((item) => item.performance);
        const rawPerfMin = Math.min(0, ...performances);
        const rawPerfMax = Math.max(0, ...performances);
        const perfStep = niceStep(Math.max(rawPerfMax - rawPerfMin, 100), 2);
        perfMin = Math.floor(rawPerfMin / perfStep) * perfStep;
        perfMax = Math.ceil(rawPerfMax / perfStep) * perfStep;
        if (perfMax <= perfMin) perfMax = perfMin + perfStep;
        perfTicks = buildTicks(perfMin, perfMax, perfStep);
      }

      const count = view.length;
      const stepX = count > 1 ? plotWidth / (count - 1) : 0;
      const xFor = (index) =>
        count > 1 ? left + index * stepX : left + plotWidth / 2;
      const yRating = (value) =>
        ratingBottom -
        ((value - ratingMin) / (ratingMax - ratingMin)) * (ratingBottom - ratingTop);
      const yPerf = (value) =>
        perfBottom - ((value - perfMin) / (perfMax - perfMin)) * (perfBottom - perfTop);

      state.points = view.map((item, index) => ({
        x: xFor(index),
        ratingY: yRating(item.rating),
      }));
      state.geometry = { left, right, top, ratingTop, ratingBottom, perfTop, perfBottom, plotWidth };

      const svg = svgEl("svg", {
        class: "chart-svg",
        viewBox: `0 0 ${width} ${height}`,
        width,
        height,
        role: "img",
        tabindex: "0",
        "aria-describedby": "chart-hint",
        "aria-label": `AtCoderレート推移グラフ。${
          state.range === "recent" ? "直近20回" : "全期間"
        }。${view[view.length - 1].contest}時点のレートは${
          view[view.length - 1].rating
        }。左右の矢印キーで各コンテストを確認できます。`,
      });

      const defs = svgEl("defs");
      const gradient = svgEl("linearGradient", {
        id: "chart-area-gradient",
        x1: "0",
        y1: "0",
        x2: "0",
        y2: "1",
      });
      gradient.append(
        svgEl("stop", { offset: "0", "stop-color": "#8a7bd8", "stop-opacity": "0.3" }),
        svgEl("stop", { offset: "1", "stop-color": "#8a7bd8", "stop-opacity": "0" })
      );
      defs.append(gradient);
      svg.append(defs);

      // Rating grid + labels.
      ratingTicks.forEach((tick) => {
        const y = yRating(tick);
        svg.append(
          svgEl("line", {
            class: "chart-grid-line",
            x1: left,
            x2: left + plotWidth,
            y1: y,
            y2: y,
          })
        );
        const label = svgEl("text", {
          class: "chart-tick",
          x: left - 7,
          y,
          "text-anchor": "end",
          "dominant-baseline": "middle",
        });
        label.textContent = formatInt(tick);
        svg.append(label);
      });

      const pointList = state.points;
      if (count > 1) {
        const linePath = pointList
          .map((point, index) => `${index === 0 ? "M" : "L"}${point.x.toFixed(2)} ${point.ratingY.toFixed(2)}`)
          .join(" ");
        const areaPath =
          `${linePath} L${pointList[pointList.length - 1].x.toFixed(2)} ${ratingBottom.toFixed(2)} ` +
          `L${pointList[0].x.toFixed(2)} ${ratingBottom.toFixed(2)} Z`;
        svg.append(svgEl("path", { class: "chart-rating-area", d: areaPath }));
        svg.append(svgEl("path", { class: "chart-rating-line", d: linePath }));
      }

      // Performance lane.
      if (hasPerf) {
        svg.append(
          svgEl("rect", {
            x: left,
            y: perfTop,
            width: plotWidth,
            height: perfBottom - perfTop,
            rx: 8,
            fill: "#f8f5fe",
          })
        );
        const laneLabel = svgEl("text", {
          class: "chart-lane-label",
          x: left,
          y: perfTop - 7,
        });
        laneLabel.textContent = "PERFORMANCE";
        svg.append(laneLabel);

        perfTicks.forEach((tick) => {
          const y = yPerf(tick);
          svg.append(
            svgEl("line", {
              class: tick === 0 ? "chart-grid-line chart-grid-line--strong" : "chart-grid-line",
              x1: left,
              x2: left + plotWidth,
              y1: y,
              y2: y,
            })
          );
          const label = svgEl("text", {
            class: "chart-tick",
            x: left - 7,
            y,
            "text-anchor": "end",
            "dominant-baseline": "middle",
          });
          label.textContent = formatInt(tick);
          svg.append(label);
        });

        const barWidth = Math.max(3, Math.min(10, stepX * 0.46 || 5));
        const zeroY = yPerf(0);
        view.forEach((item, index) => {
          const valueY = yPerf(item.performance);
          const barHeight = Math.max(1.5, Math.abs(zeroY - valueY));
          const barTop = Math.min(zeroY, valueY);
          const x = xFor(index) - barWidth / 2;
          svg.append(
            svgEl("rect", {
              class: "chart-bar",
              "data-bar-index": index,
              x,
              y: barTop,
              width: barWidth,
              height: barHeight,
              rx: Math.min(2.5, barWidth / 2),
            })
          );
        });
      }

      // X-axis contest labels.
      let labelIndices;
      if (count <= 3) {
        labelIndices = view.map((_item, index) => index);
      } else if (hasPerf) {
        labelIndices = [0, Math.floor((count - 1) / 2), count - 1];
      } else {
        labelIndices = Array.from(
          new Set([
            0,
            Math.round((count - 1) / 3),
            Math.round(((count - 1) * 2) / 3),
            count - 1,
          ])
        );
      }
      const xAxisY = height - 6;
      labelIndices.forEach((index) => {
        const isFirst = index === 0;
        const isLast = index === count - 1;
        const label = svgEl("text", {
          class: "chart-tick",
          x: isFirst ? left : isLast ? left + plotWidth : xFor(index),
          y: xAxisY,
          "text-anchor": isFirst ? "start" : isLast ? "end" : "middle",
        });
        label.textContent = view[index].contest;
        svg.append(label);
      });

      // Guide + emphasis markers (initially hidden; positioned by updateActive).
      svg.append(
        svgEl("line", {
          class: "chart-guide",
          x1: left,
          x2: left,
          y1: ratingTop,
          y2: hasPerf ? perfBottom : ratingBottom,
        })
      );

      const latestPoint = pointList[pointList.length - 1];
      svg.append(
        svgEl("circle", {
          class: `chart-dot-end tier-${tierFor(view[view.length - 1].rating)}`,
          cx: latestPoint.x,
          cy: latestPoint.ratingY,
          r: 4.5,
        })
      );

      svg.append(
        svgEl("circle", {
          class: "chart-dot-active",
          cx: latestPoint.x,
          cy: latestPoint.ratingY,
          r: 4,
        }),
        svgEl("circle", {
          class: "chart-dot-ring",
          cx: latestPoint.x,
          cy: latestPoint.ratingY,
          r: 8.5,
        })
      );

      svg.addEventListener("pointerdown", (event) => {
        selectFromPointer(event);
      });
      svg.addEventListener("pointermove", (event) => {
        if (event.pointerType === "mouse" || event.buttons > 0) {
          selectFromPointer(event);
        }
      });
      svg.addEventListener("keydown", handleKeydown);

      const previousSvg = state.svg;
      const hadFocus = previousSvg && doc.activeElement === previousSvg;
      const fallback = $(".chart__fallback", chartRoot);
      if (fallback) fallback.remove();
      if (previousSvg) previousSvg.remove();
      chartRoot.append(svg);
      chartRoot.dataset.chartReady = "true";
      state.svg = svg;

      if (barLegend) barLegend.hidden = !hasPerf;

      updateActive(false);
      if (hadFocus) svg.focus({ preventScroll: true });
    }

    function syncRangeButtons() {
      rangeButtons.forEach((button) => {
        const active = button.dataset.range === state.range;
        button.classList.toggle("is-active", active);
        button.setAttribute("aria-pressed", active ? "true" : "false");
      });
    }

    rangeButtons.forEach((button) => {
      button.addEventListener("click", () => {
        const nextRange = button.dataset.range;
        if (!nextRange || nextRange === state.range) return;
        state.range = nextRange === "all" ? "all" : "recent";
        state.activeViewIndex = (state.range === "recent"
          ? Math.min(20, validHistory.length)
          : validHistory.length) - 1;
        syncRangeButtons();
        renderChart();
      });
    });

    syncRangeButtons();
    state.activeViewIndex = Math.min(20, validHistory.length) - 1;
    renderChart();

    if ("ResizeObserver" in window) {
      let frame = 0;
      const observer = new ResizeObserver(() => {
        window.cancelAnimationFrame(frame);
        frame = window.requestAnimationFrame(() => {
          const nextWidth = Math.round(chartRoot.clientWidth || 0);
          if (nextWidth && nextWidth !== state.renderedWidth) {
            renderChart();
          }
        });
      });
      observer.observe(chartRoot);
    } else {
      let resizeTimer = 0;
      window.addEventListener("resize", () => {
        window.clearTimeout(resizeTimer);
        resizeTimer = window.setTimeout(() => {
          const nextWidth = Math.round(chartRoot.clientWidth || 0);
          if (nextWidth && nextWidth !== state.renderedWidth) renderChart();
        }, 120);
      });
    }
  }

  initChart();

  /* -------------------------------------------------------- Service worker */

  if ("serviceWorker" in navigator) {
    window.addEventListener("load", () => {
      navigator.serviceWorker.register("./sw.js").catch(() => {
        // Offline caching is an enhancement; the page still works without it.
      });
    });
  }
})();
