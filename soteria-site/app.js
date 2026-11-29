/* Soteria site behaviour: menu, tabs, header state, intake form.
   No dependencies. Everything degrades to working HTML without JS. */
(function () {
  'use strict';

  /* ---------------------------------------------------------------- menu */
  var menuBtn = document.getElementById('menuBtn');
  var mobileNav = document.getElementById('mobileNav');

  function setMenu(open) {
    menuBtn.setAttribute('aria-expanded', String(open));
    menuBtn.setAttribute('aria-label', open ? 'Close menu' : 'Open menu');
    mobileNav.dataset.open = String(open);
  }

  menuBtn.addEventListener('click', function () {
    setMenu(menuBtn.getAttribute('aria-expanded') !== 'true');
  });

  mobileNav.addEventListener('click', function (event) {
    if (event.target.closest('a')) setMenu(false);
  });

  document.addEventListener('keydown', function (event) {
    if (event.key === 'Escape' && mobileNav.dataset.open === 'true') {
      setMenu(false);
      menuBtn.focus();
    }
  });

  window.addEventListener('resize', function () {
    if (window.innerWidth >= 920 && mobileNav.dataset.open === 'true') setMenu(false);
  });

  /* --------------------------------------------------------------- tabs */
  var tabs = Array.prototype.slice.call(document.querySelectorAll('[role="tab"]'));
  var panels = Array.prototype.slice.call(document.querySelectorAll('[role="tabpanel"]'));
  var indicator = document.querySelector('.tab-indicator');

  function moveIndicator(tab) {
    if (!indicator || !tab) return;
    indicator.style.width = tab.offsetWidth + 'px';
    indicator.style.transform = 'translateX(' + tab.offsetLeft + 'px)';
  }

  function selectTab(tab, moveFocus) {
    tabs.forEach(function (item) {
      var on = item === tab;
      item.setAttribute('aria-selected', String(on));
      item.tabIndex = on ? 0 : -1;
    });
    panels.forEach(function (panel) {
      panel.hidden = panel.id !== tab.getAttribute('aria-controls');
    });
    moveIndicator(tab);
    if (moveFocus) tab.focus();
  }

  tabs.forEach(function (tab, index) {
    tab.tabIndex = tab.getAttribute('aria-selected') === 'true' ? 0 : -1;
    tab.addEventListener('click', function () { selectTab(tab, false); });
    tab.addEventListener('keydown', function (event) {
      var next = null;
      if (event.key === 'ArrowRight') next = tabs[(index + 1) % tabs.length];
      if (event.key === 'ArrowLeft') next = tabs[(index - 1 + tabs.length) % tabs.length];
      if (event.key === 'Home') next = tabs[0];
      if (event.key === 'End') next = tabs[tabs.length - 1];
      if (next) { event.preventDefault(); selectTab(next, true); }
    });
  });

  function placeIndicator() {
    var current = tabs.filter(function (tab) {
      return tab.getAttribute('aria-selected') === 'true';
    })[0];
    moveIndicator(current);
  }

  window.addEventListener('resize', placeIndicator);
  if (document.fonts && document.fonts.ready) document.fonts.ready.then(placeIndicator);
  placeIndicator();

  /* ------------------------------------------------------- header state */
  var header = document.getElementById('siteHeader');

  function updateHeader() {
    header.classList.toggle('is-scrolled', window.scrollY > 8);
  }

  window.addEventListener('scroll', updateHeader, { passive: true });
  updateHeader();

  /* --------------------------------------------------------- intake form */
  var CONTACT_EMAIL = 'hello@soteria.studio'; /* the one address to change */

  var form = document.getElementById('requestForm');
  var status = document.getElementById('formStatus');
  var fields = {
    name: form.elements.name,
    email: form.elements.email,
    domain: form.elements.domain
  };

  function setError(field, message) {
    var target = document.getElementById(field.id + '-error');
    if (message) {
      field.setAttribute('aria-invalid', 'true');
      target.textContent = message;
      target.hidden = false;
    } else {
      field.removeAttribute('aria-invalid');
      target.textContent = '';
      target.hidden = true;
    }
  }

  function validate() {
    var invalid = [];

    if (!fields.name.value.trim()) {
      setError(fields.name, 'Add the name we should reply to.');
      invalid.push(fields.name);
    } else {
      setError(fields.name, '');
    }

    var email = fields.email.value.trim();
    if (!email) {
      setError(fields.email, 'Add a work email so we can reply.');
      invalid.push(fields.email);
    } else if (!/^[^\s@]+@[^\s@]+\.[^\s@]{2,}$/.test(email)) {
      setError(fields.email, 'That address is missing an @ or a domain.');
      invalid.push(fields.email);
    } else {
      setError(fields.email, '');
    }

    if (!fields.domain.value.trim()) {
      setError(fields.domain, 'Add the domain to review, for example company.com.');
      invalid.push(fields.domain);
    } else {
      setError(fields.domain, '');
    }

    return invalid;
  }

  Object.keys(fields).forEach(function (key) {
    fields[key].addEventListener('input', function () {
      if (fields[key].getAttribute('aria-invalid') === 'true') setError(fields[key], '');
    });
  });

  form.addEventListener('submit', function (event) {
    event.preventDefault();

    var invalid = validate();
    if (invalid.length) {
      status.hidden = false;
      status.textContent = 'Three fields are needed before this can send. The first one is focused.';
      invalid[0].focus();
      return;
    }

    var domain = fields.domain.value
      .trim()
      .replace(/^https?:\/\//i, '')
      .replace(/\/.*$/, '');

    var subject = 'Diagnostic request: ' + domain;
    var body = [
      'Name: ' + fields.name.value.trim(),
      'Work email: ' + fields.email.value.trim(),
      'Domain: ' + domain,
      'Blocking: ' + form.elements.blocker.value,
      '',
      'Sent from the Soteria site.'
    ].join('\n');

    window.location.href = 'mailto:' + CONTACT_EMAIL +
      '?subject=' + encodeURIComponent(subject) +
      '&body=' + encodeURIComponent(body);

    status.hidden = false;
    status.textContent = 'Your mail client should open with the request ready to send. If it did not, write to ' +
      CONTACT_EMAIL + ' and include the domain you want reviewed.';
  });
})();
