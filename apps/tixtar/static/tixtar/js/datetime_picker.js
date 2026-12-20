if (typeof flatpickr === "function") {
  document.querySelectorAll(".datetime-picker, .date-picker").forEach((input) => {
    const withTime = input.classList.contains("datetime-picker");
    const picker = flatpickr(input, {
      enableTime: withTime,
      dateFormat: withTime ? "Y-m-d H:i" : "Y-m-d",
      locale: flatpickr.l10ns.zh || "default",
      altInput: true,
      altFormat: withTime ? "Y年m月d日 H:i" : "Y年m月d日",
      time_24hr: true
    });
    const visible = picker.mobileInput || picker.altInput;
    if (visible && input.id) {
      const label = document.querySelector('label[for="' + input.id + '"]');
      visible.id = input.id + "_display";
      if (label) label.htmlFor = visible.id;
    }
  });
}
