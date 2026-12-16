const form = document.querySelector('#filters');
const rows = [...document.querySelectorAll('tbody tr')];

function filterPlans() {
  const filters = new FormData(form);
  let count = 0;
  for (const row of rows) {
    row.hidden = Number(row.dataset.gb) < Number(filters.get('memory'))
      || (filters.has('ipv4') && row.dataset.ipv4 !== 'Included')
      || (filters.has('monthly') && row.dataset.term !== '1');
    if (!row.hidden) count++;
  }
  form.querySelector('output').value = count ? `${count} of ${rows.length} plans` : 'No matches. Try fewer filters.';
}

form.hidden = false;
form.addEventListener('change', filterPlans);
form.addEventListener('reset', () => requestAnimationFrame(filterPlans));
filterPlans();
