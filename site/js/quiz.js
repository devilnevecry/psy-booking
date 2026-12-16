// Mini-quiz "Is therapy right for you?" — supportive self-check, no diagnosis.
(function () {
  'use strict';
  var box = document.getElementById('quizStep');
  var bar = document.getElementById('quizBar');
  if (!box || !bar) return;

  var COPY = {
    ru: {
      questions: [
        { q: 'Что беспокоит вас больше всего прямо сейчас?', opts: ['Тревога и напряжение', 'Отношения с близкими', 'Выгорание и усталость', 'Поиск себя и опор'] },
        { q: 'Как давно это состояние длится?', opts: ['Несколько недель', 'Несколько месяцев', 'Больше полугода'] },
        { q: 'Как сильно это влияет на повседневную жизнь?', opts: ['Немного, но мешает', 'Заметно влияет на работу и сон', 'Сильно влияет почти каждый день'] },
        { q: 'Чего бы вы хотели от встреч?', opts: ['Спокойно разобраться', 'Лучше понять себя', 'Найти конкретные шаги'] }
      ],
      resultTitle: 'Встречи могут стать хорошей опорой',
      resultText: 'По вашим ответам поддержка психолога сейчас уместна: регулярные встречи помогают выстроить опоры и постепенно снижать напряжение.',
      softTitle: 'Похоже, достаточно мягкой поддержки',
      softText: 'Сейчас ситуация выглядит управляемой. Если захотите разобраться глубже — диагностическая встреча поможет понять, что именно вам нужно.',
      crisis: 'Если вам или кому-то рядом угрожает опасность, позвоните по единому номеру экстренных служб 112 (в России).',
      cta: 'Выбрать время',
      restart: 'Пройти ещё раз'
    },
    en: {
      questions: [
        { q: 'What worries you the most right now?', opts: ['Anxiety and tension', 'Relationships with loved ones', 'Burnout and tiredness', 'Finding myself and support'] },
        { q: 'How long has this been going on?', opts: ['A few weeks', 'A few months', 'More than six months'] },
        { q: 'How much does it affect your daily life?', opts: ['A little, but it gets in the way', 'Noticeably affects work and sleep', 'Strongly affects almost every day'] },
        { q: 'What would you like from the sessions?', opts: ['To calmly sort things out', 'To understand myself better', 'To find concrete steps'] }
      ],
      resultTitle: 'Sessions could be a good anchor',
      resultText: 'Based on your answers, support from a psychologist makes sense now: regular sessions help build inner anchors and gradually reduce tension.',
      softTitle: 'It looks like gentle support may be enough',
      softText: 'Right now the situation seems manageable. If you want to look deeper, a diagnostic session can help clarify what you need.',
      crisis: 'If you or someone near you is in danger, call your local emergency number (112 in Russia).',
      cta: 'Choose a time',
      restart: 'Take it again'
    }
  };

  var step = 0;
  var answers = [];
  var goalFired = false;

  function lang() { return window.SITE_LANG === 'en' ? 'en' : 'ru'; }
  function copy() { return COPY[lang()]; }

  function el(tag, cls, text) {
    var n = document.createElement(tag);
    if (cls) n.className = cls;
    if (text != null) n.textContent = text;
    return n;
  }

  function render() {
    var c = copy();
    box.textContent = '';
    bar.style.width = Math.round((step / c.questions.length) * 100) + '%';
    if (step >= c.questions.length) {
      if (!goalFired) { goalFired = true; if (window.trackGoal) window.trackGoal('quiz_complete'); }
      var strong = answers[2] === 2 || (answers[1] === 2 && answers[2] === 1);
      var wrap = el('div', 'quiz-enter');
      wrap.appendChild(el('h3', null, strong ? c.resultTitle : c.softTitle));
      wrap.appendChild(el('p', null, strong ? c.resultText : c.softText));
      var crisis = el('p', 'quiz-note', c.crisis);
      wrap.appendChild(crisis);
      var cta = el('a', 'btn btn-primary', c.cta);
      cta.href = '#booking';
      var restart = el('button', 'btn btn-glass-light', c.restart);
      restart.type = 'button';
      restart.addEventListener('click', function () { step = 0; answers = []; render(); });
      var row = el('div', 'cta-row');
      row.appendChild(cta);
      row.appendChild(restart);
      wrap.appendChild(row);
      box.appendChild(wrap);
      bar.style.width = '100%';
      return;
    }
    var item = c.questions[step];
    var wrap2 = el('div', 'quiz-enter');
    wrap2.appendChild(el('h3', null, item.q));
    var opts = el('div', 'quiz-opts');
    item.opts.forEach(function (label, i) {
      var b = el('button', 'quiz-opt', label);
      b.type = 'button';
      b.addEventListener('click', function () {
        answers[step] = i;
        step++;
        render();
      });
      opts.appendChild(b);
    });
    wrap2.appendChild(opts);
    box.appendChild(wrap2);
  }

  document.addEventListener('langchange', render);
  render();
})();
