export const Icon = ({ id, cls = "icon" }: { id: string; cls?: string }) => (
  <svg className={cls} aria-hidden="true"><use href={`#${id}`} /></svg>
);
