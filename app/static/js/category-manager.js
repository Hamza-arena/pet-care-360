(() => {
  'use strict';

  const modal = document.getElementById('categoryManager');
  if (!modal) return;

  const apiUrl = modal.dataset.apiUrl;
  const select = document.getElementById('pharmacyCategorySelect');
  const rows = document.getElementById('categoryManagerRows');
  const message = document.getElementById('categoryManagerMessage');
  const addForm = document.getElementById('categoryAddForm');
  const nameInput = document.getElementById('newCategoryName');
  const csrfToken = document.querySelector('input[name="csrf_token"]')?.value;
  let categories = [];

  function showMessage(text, isError = false) {
    message.textContent = text;
    message.className = `alert ${isError ? 'alert-danger' : 'alert-success'}`;
  }

  async function request(url, method = 'GET', body) {
    const response = await fetch(url, {
      method,
      headers: {
        ...(body ? { 'Content-Type': 'application/json' } : {}),
        ...(csrfToken ? { 'X-CSRFToken': csrfToken } : {}),
      },
      ...(body ? { body: JSON.stringify(body) } : {}),
    });
    const result = response.status === 204 ? {} : await response.json();
    if (!response.ok) throw new Error(result.error || 'Could not save category.');
    return result;
  }

  function refreshSelect(preferredValue) {
    const selected = preferredValue ?? select.value;
    select.replaceChildren();
    categories.forEach((category) => {
      const option = document.createElement('option');
      option.value = category.name;
      option.textContent = category.name;
      select.appendChild(option);
    });
    if (categories.some((category) => category.name === selected)) {
      select.value = selected;
    }
  }

  function renderRows() {
    rows.replaceChildren();
    categories.forEach((category) => {
      const tr = document.createElement('tr');
      const nameCell = document.createElement('td');
      const input = document.createElement('input');
      input.className = 'form-control form-control-sm';
      input.maxLength = 50;
      input.value = category.name;
      input.setAttribute('aria-label', `Category name: ${category.name}`);
      nameCell.appendChild(input);

      const actions = document.createElement('td');
      actions.className = 'text-end text-nowrap';
      const save = document.createElement('button');
      save.type = 'button';
      save.className = 'btn btn-sm btn-outline-primary me-1';
      save.textContent = 'Save';
      save.addEventListener('click', async () => {
        try {
          const updated = await request(`${apiUrl}/${category.id}`, 'PATCH', { name: input.value });
          categories = categories.map((item) => item.id === updated.id ? updated : item);
          refreshSelect(select.value === category.name ? updated.name : select.value);
          renderRows();
          showMessage('Category updated.');
        } catch (error) { showMessage(error.message, true); }
      });

      const remove = document.createElement('button');
      remove.type = 'button';
      remove.className = 'btn btn-sm btn-outline-danger';
      remove.textContent = 'Delete';
      remove.addEventListener('click', async () => {
        try {
          await request(`${apiUrl}/${category.id}`, 'DELETE');
          categories = categories.filter((item) => item.id !== category.id);
          refreshSelect();
          renderRows();
          showMessage('Category deleted.');
        } catch (error) { showMessage(error.message, true); }
      });
      actions.append(save, remove);
      tr.append(nameCell, actions);
      rows.appendChild(tr);
    });
  }

  async function loadCategories() {
    try {
      categories = await request(apiUrl);
      refreshSelect();
      renderRows();
      message.classList.add('d-none');
    } catch (error) { showMessage(error.message, true); }
  }

  addForm.addEventListener('submit', async (event) => {
    event.preventDefault();
    try {
      const created = await request(apiUrl, 'POST', { name: nameInput.value });
      categories.push(created);
      categories.sort((a, b) => a.name.localeCompare(b.name));
      refreshSelect(created.name);
      renderRows();
      nameInput.value = '';
      showMessage('Category added.');
    } catch (error) { showMessage(error.message, true); }
  });

  modal.addEventListener('show.bs.modal', loadCategories);
  if (window.location.hash === '#categoryManager' && window.bootstrap) {
    window.bootstrap.Modal.getOrCreateInstance(modal).show();
  }
})();
