(() => {
  const menuToggle = document.querySelector('[data-menu-toggle]');
  const menuClose = document.querySelector('[data-menu-close]');
  const closeMenu = () => document.body.classList.remove('menu-open');
  if (menuToggle) menuToggle.addEventListener('click', () => document.body.classList.toggle('menu-open'));
  if (menuClose) menuClose.addEventListener('click', closeMenu);

  document.querySelectorAll('[data-dismiss]').forEach((button) => {
    button.addEventListener('click', () => button.closest('.flash')?.remove());
  });

  document.querySelectorAll('form[data-confirm]').forEach((form) => {
    form.addEventListener('submit', (event) => {
      const message = form.getAttribute('data-confirm') || 'Подтвердить действие?';
      if (!window.confirm(message)) event.preventDefault();
    });
  });

  const categoryField = document.querySelector('[data-category-field]');
  const operationAmount = document.querySelector('#operation-amount');
  const typeRadios = document.querySelectorAll('input[name="kind"]');
  const categorySelect = document.querySelector('#operation-category');
  const updateOperationForm = () => {
    const selected = document.querySelector('input[name="kind"]:checked')?.value || 'expense';
    if (categoryField) {
      categoryField.hidden = selected !== 'expense';
      if (categorySelect) categorySelect.required = selected === 'expense';
    }
    if (operationAmount) operationAmount.setAttribute('aria-label', selected === 'income' ? 'Сумма дохода' : 'Сумма расхода');
  };
  typeRadios.forEach((radio) => radio.addEventListener('change', updateOperationForm));
  updateOperationForm();

  const dateInput = document.querySelector('#operation-date');
  const monthInput = document.querySelector('#top-month');
  if (monthInput) {
    // Native select is used instead of a nearly transparent month input: it opens
    // consistently on click in supported browsers and works with keyboard input.
    monthInput.addEventListener('change', () => {
      if (monthInput.form) monthInput.form.submit();
    });
  }
  if (dateInput && monthInput) {
    const month = monthInput.value;
    if (!dateInput.value || !dateInput.value.startsWith(`${month}-`)) dateInput.value = `${month}-01`;
    dateInput.min = `${month}-01`;
    const [year, monthNumber] = month.split('-').map(Number);
    const lastDay = new Date(year, monthNumber, 0).getDate();
    dateInput.max = `${month}-${String(lastDay).padStart(2, '0')}`;
  }
})();
