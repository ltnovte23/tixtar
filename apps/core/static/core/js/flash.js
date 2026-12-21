for (const button of document.querySelectorAll("[data-flash-dismiss]")) {
  const message = button.closest(".flash-message");
  const group = message.parentElement;
  let timer;

  function dismiss() {
    clearTimeout(timer);
    message.remove();
    if (!group.querySelector(".flash-message")) group.remove();
  }

  button.hidden = false;
  button.addEventListener("click", dismiss);
  if (message.hasAttribute("data-flash-auto-dismiss")) {
    timer = setTimeout(() => {
      if (message.contains(document.activeElement)) {
        message.addEventListener("focusout", dismiss, {once: true});
      } else {
        dismiss();
      }
    }, 30000);
  }
}
