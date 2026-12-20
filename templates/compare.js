const form = document.querySelector('#filters');
const rows = [...document.querySelectorAll('tbody tr')];
const presets = [...document.querySelectorAll('.compare-presets a')];
const result = document.querySelector('.compare-result');
const heading = result.querySelector('.compare-result-heading');
const count = result.querySelector('.compare-result-count');
const price = result.querySelector('.compare-result-price');
const plan = result.querySelector('.compare-result-plan');
const billing = result.querySelector('.compare-result-billing');
const memoryFilter = form.elements.namedItem('memory');
const ipv4Filter = form.elements.namedItem('ipv4');
const monthlyFilter = form.elements.namedItem('monthly');

function applyFilters(params) {
  memoryFilter.value = params.get('memory') || '0';
  if (!memoryFilter.value) memoryFilter.value = '0';
  ipv4Filter.checked = params.get('ipv4') === '1';
  monthlyFilter.checked = params.get('monthly') === '1';

  const active = new URLSearchParams();
  if (ipv4Filter.checked) active.set('ipv4', '1');
  if (monthlyFilter.checked) active.set('monthly', '1');
  if (memoryFilter.value !== '0') active.set('memory', memoryFilter.value);

  let matches = 0;
  let cheapest;
  for (const row of rows) {
    row.hidden = Number(row.dataset.gb) < Number(memoryFilter.value)
      || (ipv4Filter.checked && row.dataset.ipv4 !== 'Included')
      || (monthlyFilter.checked && row.dataset.monthly !== '1');
    if (!row.hidden) {
      matches++;
      if (!cheapest && row.dataset.verifiedPrice) cheapest = row.dataset;
    }
  }
  heading.textContent = matches ? 'Lowest verified rate' : 'No matching plans';
  count.textContent = `${matches} of ${rows.length} plans`;
  price.textContent = cheapest ? `${cheapest.verifiedPrice}/mo` : '';
  plan.textContent = cheapest ? cheapest.planLabel : '';
  billing.textContent = cheapest ? [
    cheapest.billing,
    cheapest.ipv4 === 'Included' ? 'Public IPv4 included.' : `IP entitlement: ${cheapest.ipv4}.`,
  ].join(' ') : matches ? 'No matching plan has a verified price.' : 'Try clearing a filter.';
  for (const preset of presets) {
    if (preset.search.slice(1) === active.toString()) preset.setAttribute('aria-current', 'true');
    else preset.removeAttribute('aria-current');
  }
  return active;
}

function navigateToFilters(params) {
  const active = applyFilters(params);
  const url = new URL(location.href);
  for (const name of ['ipv4', 'monthly', 'memory']) url.searchParams.delete(name);
  for (const [name, value] of active) url.searchParams.set(name, value);
  if (url.href !== location.href) history.pushState(null, '', url);
}

for (const preset of presets) {
  preset.addEventListener('click', event => {
    if (event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
    event.preventDefault();
    navigateToFilters(new URLSearchParams(preset.search));
  });
}
form.addEventListener('change', () => {
  const params = new URLSearchParams(new FormData(form));
  for (const name of ['ipv4', 'monthly']) {
    if (params.has(name)) params.set(name, '1');
  }
  navigateToFilters(params);
});
form.addEventListener('reset', event => {
  event.preventDefault();
  navigateToFilters(new URLSearchParams());
});
window.addEventListener('popstate', () => applyFilters(new URLSearchParams(location.search)));
applyFilters(new URLSearchParams(location.search));
result.hidden = false;
form.hidden = false;
