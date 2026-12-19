/**
 * Read-only RPJ L2 browser subscriber.
 *
 * Obtain a short-lived read token from an authenticated application endpoint;
 * never hard-code a shared production token in a public static bundle.
 */
export function subscribeRPJ({
  url,
  token,
  onEvent = () => {},
  onError = () => {},
  WebSocketImpl = globalThis.WebSocket,
}) {
  if (typeof url !== "string" || !/^wss?:\/\//i.test(url)) {
    throw new TypeError("url must be a ws:// or wss:// URL");
  }
  if (typeof token !== "string" || token.length < 16) {
    throw new TypeError("a short-lived subscriber token is required");
  }
  if (typeof WebSocketImpl !== "function") {
    throw new Error("WebSocket is unavailable in this browser");
  }

  const socket = new WebSocketImpl(url);
  let subscribed = false;

  socket.addEventListener("open", () => {
    socket.send(JSON.stringify({ op: "subscribe", token }));
  });

  socket.addEventListener("message", (message) => {
    let event;
    try {
      event = JSON.parse(message.data);
    } catch {
      onError(new Error("RPJ stream sent invalid JSON"));
      return;
    }
    if (event?.type === "rpj.subscribed") subscribed = true;
    if (event?.type === "rpj.error") {
      onError(new Error(event.error || "RPJ stream error"));
      return;
    }
    onEvent(event);
  });

  socket.addEventListener("error", () => onError(new Error("RPJ WebSocket transport error")));

  return {
    socket,
    get subscribed() {
      return subscribed;
    },
    close(code = 1000, reason = "client closed") {
      socket.close(code, reason);
    },
  };
}
