import { Icon } from "./Icon";

export function CopyCmd({ cmd, toast }: { cmd: string; toast: (m: string) => void }) {
  return (
    <div className="cmd"><code>{cmd}</code>
      <button className="btn btn-sm btn-ghost" aria-label="Copy command"
        onClick={() => (navigator.clipboard ? navigator.clipboard.writeText(cmd) : Promise.reject()).then(() => toast("Command copied"), () => toast("Select the text to copy"))}>
        <Icon id="i-copy" />
      </button>
    </div>
  );
}
