(() => {
  "use strict";

  // Each fresh AI comment gets one timed appearance. Likes live only on that appearance.
  window.createSpeechBubbles = ({ root, onMask }) => {
    let displayMs = 20000;
    const GAP_MS = 450;
    const queue = [];
    const seen = new Set();
    const english = new Map();
    let current = null;
    let displayTimer = null;
    let gapTimer = null;
    let suspended = false;
    let waiting = false;
    const personaIcons = {
      affirmative: "🔥", skeptic: "🧊", neutral: "⚖️", wild: "🎲", genius: "🧠",
    };

    const refreshMask = () => {
      onMask();
      requestAnimationFrame(onMask);
    };

    function clearCurrent() {
      current = null;
      root.replaceChildren();
      refreshMask();
    }

    function showWaiting() {
      if (!waiting || suspended || root.firstElementChild?.classList.contains("waiting")) return;
      const banner = document.createElement("article");
      banner.className = "lower-third waiting hit";
      const identity = document.createElement("div");
      identity.className = "lower-third-identity";
      const monogram = document.createElement("span");
      monogram.className = "lower-third-monogram";
      monogram.textContent = "AI";
      const name = document.createElement("span");
      name.className = "lower-third-name";
      name.textContent = "AI コメント";
      identity.append(monogram, name);
      const comment = document.createElement("p");
      comment.className = "lower-third-comment";
      comment.textContent = "会議の発言を待っています";
      banner.append(identity, comment);
      banner.addEventListener("animationend", refreshMask, { once: true });
      root.replaceChildren(banner);
      refreshMask();
    }

    function scheduleNext() {
      clearTimeout(displayTimer);
      clearTimeout(gapTimer);
      displayTimer = setTimeout(() => {
        root.firstElementChild?.classList.add("leaving");
        gapTimer = setTimeout(() => {
          clearCurrent();
          gapTimer = setTimeout(showNext, GAP_MS);
        }, 350);
      }, displayMs - 350);
    }

    function showNext() {
      if (suspended || current) return;
      if (!queue.length) {
        showWaiting();
        return;
      }
      current = queue.shift();
      const banner = document.createElement("article");
      banner.className = "lower-third hit";
      banner.dataset.persona = current.id;

      const identity = document.createElement("div");
      identity.className = "lower-third-identity";
      const monogram = document.createElement("span");
      monogram.className = "lower-third-monogram";
      monogram.textContent = current.emoji || personaIcons[current.id] || "💬";
      const name = document.createElement("span");
      name.className = "lower-third-name";
      name.textContent = current.name;
      identity.append(monogram, name);

      const comment = document.createElement("p");
      comment.className = "lower-third-comment";
      comment.textContent = current.text;

      const like = document.createElement("button");
      like.type = "button";
      like.className = "lower-third-like hit";
      like.setAttribute("aria-label", current.name + "のコメントにいいね");
      like.setAttribute("aria-pressed", "false");
      like.innerHTML = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M20.8 4.6a5.5 5.5 0 0 0-7.8 0L12 5.7l-1.1-1.1a5.5 5.5 0 0 0-7.8 7.8L12 21l8.8-8.6a5.5 5.5 0 0 0 0-7.8Z"/></svg><span>いいね</span>';
      like.addEventListener("click", () => {
        const liked = like.getAttribute("aria-pressed") === "true";
        like.setAttribute("aria-pressed", String(!liked));
      });

      const body = document.createElement("div");
      body.className = "lower-third-body";
      body.append(comment);
      body.dataset.key = current.id + "\u0000" + current.text;
      const known = english.get(body.dataset.key);
      if (known) body.append(englishLine(known));

      banner.append(identity, body, like);
      banner.addEventListener("animationend", refreshMask, { once: true });
      root.replaceChildren(banner);
      scheduleNext();
      refreshMask();
    }

    function englishLine(en) {
      const line = document.createElement("p");
      line.className = "lower-third-en";
      line.textContent = en;
      return line;
    }

    // 英訳は日本語の後から届く。表示中ならその場で追記し、待機中なら表示時に使う。
    function translation(item) {
      const en = typeof item?.en === "string" ? item.en.trim() : "";
      if (!en || typeof item?.id !== "string" || typeof item?.text !== "string") return;
      const key = item.id + "\u0000" + item.text.trim();
      english.set(key, en);
      if (english.size > 200) english.delete(english.keys().next().value);
      const body = root.querySelector(".lower-third-body");
      if (body && body.dataset.key === key && !body.querySelector(".lower-third-en")) {
        const line = englishLine(en);
        line.classList.add("late");
        body.append(line);
        refreshMask();
      }
    }

    function personas(items) {
      if (!Array.isArray(items)) return;
      for (const item of items) {
        const id = typeof item?.id === "string" ? item.id : "";
        const text = typeof item?.text === "string" ? item.text.trim() : "";
        if (!id) continue;
        if (!text) {
          waiting = true;
          continue;
        }
        const key = id + "\u0000" + text;
        if (seen.has(key)) continue;
        seen.add(key);
        queue.push({ id, name: item.name || "AI", emoji: item.emoji, text });
      }
      if (seen.size > 200) seen.delete(seen.values().next().value);
      showNext();
    }

    return {
      personas,
      translation,
      setDisplaySeconds(value) {
        if (!Number.isFinite(value) || value < 1 || value * 1000 === displayMs) return;
        displayMs = value * 1000;
        if (current) scheduleNext();
      },
      setSuspended(value) {
        suspended = value;
        root.hidden = value;
        if (!value) showNext();
      },
    };
  };
})();
