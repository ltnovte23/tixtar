document.addEventListener("DOMContentLoaded", function() {
  const labels = document.querySelectorAll("form p:has(input[type='checkbox']) label");
  labels.forEach(function(label) {
    if (label.innerHTML.includes("：")) {
      label.innerHTML = label.innerHTML.replace("：", "");
    }
    if (label.innerHTML.includes(":")) {
      label.innerHTML = label.innerHTML.replace(":", "");
    }
  });
});
