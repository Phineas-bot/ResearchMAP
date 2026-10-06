/** Sends the browser back to the agent: a full page load at the agent's own address. */
export function leaveFor(url: string): void {
  window.location.assign(url);
}
