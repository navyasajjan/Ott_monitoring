import { Icon } from "./Icon";

export const Toast = ({ msg }: { msg: string | null }) => (
  <div className={`toast glass-strong${msg ? " on" : ""}`} role="status" aria-live="polite"><Icon id="i-check" /><span>{msg}</span></div>
);
