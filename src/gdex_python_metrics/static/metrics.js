// Column letter buttons: click adds the letter to -C; Shift+click adds it to -O
// (Alt as well: lowercase, i.e. descending).
document.querySelectorAll('button.letter').forEach(function (btn) {
  btn.addEventListener('click', function (ev) {
    var letter = btn.dataset.letter;
    var target = document.getElementById(ev.shiftKey ? 'O' : 'C');
    if (ev.shiftKey && ev.altKey) letter = letter.toLowerCase();
    target.value += letter;
    target.focus();
  });
});
