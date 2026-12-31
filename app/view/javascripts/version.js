const versionLabel = document.getElementById("app-version");
if (versionLabel) {
  fetch("/version")
    .then((response) => (response.ok ? response.json() : Promise.reject()))
    .then((data) => {
      if (typeof data.version === "string")
        versionLabel.textContent = `Version ${data.version}`;
    })
    .catch(() => {});
}