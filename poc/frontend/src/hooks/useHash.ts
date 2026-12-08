import { useEffect, useState } from "react";

export const useHash = () => {
  const [hash, setHash] = useState(() => location.hash.slice(1) || "projects");
  useEffect(() => {
    const on = () => { setHash(location.hash.slice(1) || "projects"); window.scrollTo({ top: 0 }); };
    window.addEventListener("hashchange", on);
    return () => window.removeEventListener("hashchange", on);
  }, []);
  return hash;
};
