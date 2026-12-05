// Self-hosted videos with HLS, played by Video.js
luffy.do(() => {
  const hlsSource = "source[type='application/vnd.apple.mpegurl']";
  const hlsVideos = [
    ...document.querySelectorAll(`video.lf-media ${hlsSource}`),
  ].map(({ parentNode }) => parentNode);
  if (hlsVideos.length === 0) return;

  // Video.js 10 needs MSE and a recent browser: :has() for Firefox 121,
  // color-mix() and oklch() for Chrome 111, adoptedStyleSheets for Safari 16.4
  // (it also covers ES2022). Browsers not matching the gate will fallback
  // either to native HLS or to the progressive MP4 video.
  //
  // https://videojs.org/docs/framework/html/guides/browser-support
  const mse = window.MediaSource || window.ManagedMediaSource;
  if (
    !mse ||
    !CSS.supports("selector(:has(a))") ||
    !CSS.supports("color", "color-mix(in oklch, red, red)") ||
    !("adoptedStyleSheets" in Document.prototype)
  )
    return;

  const language = document.documentElement.lang.slice(0, 2);

  luffy.load("videojs.js", () => {
    const videos = hlsVideos.map((oldVideo) => {
      // <media-i18n> takes the language from the document, <video-player>
      // owns the state, <video-neutral-skin> draws the controls.
      const i18n = document.createElement("media-i18n");
      const player = document.createElement("video-player");
      const skin = document.createElement("video-neutral-skin");
      const video = document.createElement("hls-video");

      skin.className = oldVideo.className;
      player.setAttribute("poster", oldVideo.poster);
      player.setAttribute(
        "default-playback-rates",
        "0.75 0.9 1 1.1 1.25 1.5 1.75 2",
      );
      video.setAttribute("playsinline", "");
      video.setAttribute("crossorigin", oldVideo.crossOrigin);
      video.setAttribute("preload", oldVideo.preload);
      video.setAttribute("src", oldVideo.querySelector(hlsSource).src);
      video.append(...oldVideo.querySelectorAll("track"));
      // Controls are hidden until the first play. Load chapters and
      // thumbnails only then.
      video.addEventListener(
        "play",
        () =>
          video
            .querySelectorAll(
              "track[kind=chapters], track[kind=metadata][label=thumbnails]",
            )
            .forEach((track) => track.setAttribute("default", "")),
        { once: true },
      );

      // Switch audio track to match the document language. The tracks are
      // added one by one, wait for the whole list before choosing.
      video.audioTracks.addEventListener(
        "addtrack",
        () =>
          queueMicrotask(() => {
            const track = [...video.audioTracks].find(
              (audio) => audio.language?.slice(0, 2) === language,
            );
            if (track) track.enabled = true;
          }),
        { once: true },
      );

      // Firefox does not have ::-webkit-media-text-track-container that is used
      // by Video.js to position subtitles when controls are displayed. Move
      // them up while the controls are visible.
      // https://github.com/videojs/video.js/issues/9303
      if (!CSS.supports("selector(::-webkit-media-text-track-container)")) {
        const container = skin.shadowRoot.querySelector("media-container");
        const controls = container.querySelector(".video-controls-content");
        const gap = 12;
        const place = () => {
          // Bottom of the cues, as a percentage of the player height.
          const height = container.clientHeight;
          const bottom = container.hasAttribute("data-controls-visible")
            ? controls.offsetTop
            : height;
          const line = ((bottom - gap) / height) * 100;
          for (const track of video.textTracks)
            for (const cue of track.mode === "showing" ? track.cues : []) {
              cue.snapToLines = false;
              cue.lineAlign = "center"; // this should be "end"
              cue.line = line;
            }
        };
        video.textTracks.addEventListener("change", place);
        video.target.addEventListener("load", place, true);
        new MutationObserver(place).observe(container, {
          attributeFilter: ["data-controls-visible"],
        });
        new ResizeObserver(place).observe(container);
      }

      // Drop the picture-in-picture button.
      skin.shadowRoot.querySelector("media-pip-button")?.remove();

      skin.append(video);
      player.append(skin);
      i18n.append(player);
      oldVideo.replaceWith(i18n);
      return video;
    });

    videos.forEach((video) => {
      // Pause other videos when playing a new one
      video.addEventListener(
        "play",
        ({ target }) => {
          videos.forEach((ovideo) => {
            if (target !== ovideo && !ovideo.paused) ovideo.pause();
          });
        },
        false,
      );
      // Count for analytics, only on the first play
      video.addEventListener(
        "play",
        () => luffy.count?.({ event: "play-video", title: "Play a video" }),
        { once: true },
      );
    });
  });
});

// Make seek-to links work
luffy.do(() => {
  const seekLinks = document.querySelectorAll("a[href^='#video:seek-']");
  seekLinks.forEach((seekLink) => {
    seekLink.addEventListener("click", (event) => {
      event.preventDefault();

      const seekTo = parseInt(seekLink.hash.slice(12), 10);
      const videos = document.querySelectorAll("video, hls-video");

      // Look for the nearest video before that
      for (let i = videos.length - 1; i >= 0; i--) {
        if (
          seekLink.compareDocumentPosition(videos[i]) &
          Node.DOCUMENT_POSITION_PRECEDING
        ) {
          videos[i].currentTime = seekTo;
          if (videos[i].paused) videos[i].play();

          // Scroll element into view if needed. An <hls-video> has no box of
          // its own, the skin around it has one.
          const box = videos[i].closest("video-neutral-skin") ?? videos[i];
          const rect = box.getBoundingClientRect();
          if (
            rect.top >= 0 &&
            rect.bottom <=
              (window.innerHeight || document.documentElement.clientHeight)
          )
            break;
          box.scrollIntoView();
          break;
        }
      }
    });
  });
});
