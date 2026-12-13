const controls = document.querySelector('.switch');
const preview = document.querySelector('#preview');
const expand = document.querySelector('#expand');
const descriptions = {
  agents: 'Agents page with Claude Desktop connected.',
  activity: 'Activity page showing recent tool calls, durations and failures.'
};

controls.hidden = false;
for (const button of controls.children) {
  button.addEventListener('click', () => {
    const page = button.dataset.page;
    const url = 'assets/' + page + '.png';
    preview.href = expand.href = preview.firstElementChild.src = url;
    preview.firstElementChild.alt = descriptions[page] + ' Open full screenshot.';
    for (const option of controls.children) {
      option.setAttribute('aria-pressed', String(option === button));
    }
  });
}
