const root = document.documentElement;
const read = key => {
  try { return localStorage.getItem("oea-" + key); } catch { return null; }
};
root.lang = read("language") === "en" ? "en" : "zh-CN";
root.dataset.theme = read("theme") === "dark" ? "dark" : "light";
root.style.colorScheme = root.dataset.theme;
