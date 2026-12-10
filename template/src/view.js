import { createLiveClient, formatAge } from "@tailnet-app-kit/core/client";

const AGE_TICK_MS = 1000;

export function mountView(root, { pollIntervalSeconds, maxBackoffSeconds, ...clientOptions }) {
  const part = (name) => root.querySelector(`[data-view="${name}"]`);
  const data = part("data");
  const age = part("age");
  const stale = part("stale");
  const refresh = part("refresh");

  const render = (view) => {
    data.textContent = view.data === undefined ? "" : JSON.stringify(view.data, null, 2);
    stale.hidden = !view.stale;
    age.textContent = formatAge(view.ageSeconds);
  };

  const live = createLiveClient({
    base: root.baseURI,
    pollIntervalSeconds,
    maxBackoffSeconds,
    ...clientOptions,
    onChange: render,
  });
  refresh.addEventListener("click", () => live.refresh());
  const ticker = setInterval(() => render(live.state()), AGE_TICK_MS);
  live.start();

  return {
    live,
    stop() {
      clearInterval(ticker);
      live.stop();
    },
  };
}
