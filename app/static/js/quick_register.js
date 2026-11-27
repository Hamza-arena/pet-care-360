/**
 * Quick Register Offcanvas (Owner + Pet, or Owner-only)
 */
(function () {
  var offcanvasEl = document.getElementById('quickRegisterOffcanvas');
  if (!offcanvasEl || typeof bootstrap === 'undefined') return;

  var offcanvas = new bootstrap.Offcanvas(offcanvasEl);
  var form = document.getElementById('quickRegisterForm');
  var titleEl = document.getElementById('quickRegisterTitle');
  var subtitleEl = document.getElementById('quickRegisterSubtitle');
  var globalErr = document.getElementById('qrGlobalError');
  var petSection = document.getElementById('qrPetSection');
  var fullFormLink = document.getElementById('qrFullFormLink');

  var phoneInput = document.getElementById('qrOwnerPhone');
  var firstNameInput = document.getElementById('qrOwnerFirstName');
  var lastNameInput = document.getElementById('qrOwnerLastName');
  var dupBox = document.getElementById('qrDuplicateMatches');
  var existingOwnerId = document.getElementById('qrExistingOwnerId');
  var existingOwnerBanner = document.getElementById('qrExistingOwnerBanner');
  var existingOwnerLabel = document.getElementById('qrExistingOwnerLabel');
  var newOwnerFields = document.getElementById('qrNewOwnerFields');
  var clearExistingBtn = document.getElementById('qrClearExistingOwner');

  var petNameInput = document.getElementById('qrPetName');
  var speciesSelect = document.getElementById('qrPetSpecies');
  var breedSelect = document.getElementById('qrPetBreed');
  var genderSelect = document.getElementById('qrPetGender');
  var submitBtn = document.getElementById('qrSubmitBtn');

  var state = {
    mode: 'pet', // 'pet' | 'owner'
    targetSelect: null,
    confirmDuplicate: false,
    speciesLoaded: false,
  };

  function getCsrfToken() {
    var meta = document.querySelector('meta[name="csrf-token"]');
    return meta ? meta.getAttribute('content') : '';
  }

  function clearErrors() {
    globalErr.classList.add('d-none');
    globalErr.textContent = '';
    [
      [phoneInput, 'qrErrOwnerPhone'],
      [firstNameInput, 'qrErrOwnerFirstName'],
      [lastNameInput, 'qrErrOwnerLastName'],
      [petNameInput, 'qrErrPetName'],
      [speciesSelect, 'qrErrPetSpecies'],
      [breedSelect, 'qrErrPetBreed'],
    ].forEach(function (pair) {
      pair[0].classList.remove('is-invalid');
      var errEl = document.getElementById(pair[1]);
      if (errEl) {
        errEl.textContent = '';
        errEl.classList.remove('d-block');
      }
    });
  }

  function showFieldError(inputEl, errId, msg) {
    if (inputEl) inputEl.classList.add('is-invalid');
    var errEl = document.getElementById(errId);
    if (errEl) {
      errEl.textContent = msg;
      errEl.classList.add('d-block');
    }
  }

  function setExistingOwner(id, label) {
    existingOwnerId.value = String(id);
    existingOwnerLabel.textContent = label;
    existingOwnerBanner.classList.remove('d-none');
    clearExistingBtn.classList.remove('d-none');
    newOwnerFields.classList.add('d-none');
    dupBox.classList.add('d-none');
  }

  function clearExistingOwner() {
    existingOwnerId.value = '';
    existingOwnerLabel.textContent = '';
    existingOwnerBanner.classList.add('d-none');
    clearExistingBtn.classList.add('d-none');
    newOwnerFields.classList.remove('d-none');
    state.confirmDuplicate = false;
  }

  clearExistingBtn.addEventListener('click', function () {
    clearExistingOwner();
    phoneInput.focus();
  });

  function loadSpecies() {
    if (state.speciesLoaded) return Promise.resolve();
    return fetch('/lookup/species', { credentials: 'same-origin' })
      .then(function (r) { return r.json(); })
      .then(function (data) {
        speciesSelect.innerHTML = '<option value="">Select species...</option>';
        (data.results || []).forEach(function (s) {
          var opt = document.createElement('option');
          opt.value = s.id;
          opt.textContent = s.text;
          speciesSelect.appendChild(opt);
        });
        state.speciesLoaded = true;
      })
      .catch(function () {});
  }

  function loadBreeds(speciesId) {
    breedSelect.innerHTML = '<option value="">Mixed / Unknown</option>';
    if (!speciesId) return;
    fetch('/lookup/breed?species_id=' + encodeURIComponent(speciesId), { credentials: 'same-origin' })
      .then(function (r) { return r.json(); })
      .then(function (data) {
        (data.results || []).forEach(function (b) {
          var opt = document.createElement('option');
          opt.value = b.id;
          opt.textContent = b.text;
          breedSelect.appendChild(opt);
        });
      })
      .catch(function () {});
  }

  speciesSelect.addEventListener('change', function () {
    loadBreeds(speciesSelect.value);
  });

  // Debounced phone duplicate check
  var phoneTimer = null;
  phoneInput.addEventListener('input', function () {
    state.confirmDuplicate = false;
    clearTimeout(phoneTimer);
    var val = phoneInput.value.trim();
    if (val.length < 5) {
      dupBox.classList.add('d-none');
      dupBox.innerHTML = '';
      return;
    }
    phoneTimer = setTimeout(function () {
      fetch('/owners/check-phone?phone=' + encodeURIComponent(val), { credentials: 'same-origin' })
        .then(function (r) { return r.ok ? r.json() : { matches: [] }; })
        .then(function (data) {
          var matches = data.matches || [];
          if (!matches.length) {
            dupBox.classList.add('d-none');
            dupBox.innerHTML = '';
            return;
          }
          dupBox.innerHTML = '';
          var card = document.createElement('div');
          card.className = 'border rounded p-2 bg-light small';
          var hdr = document.createElement('div');
          hdr.className = 'fw-semibold mb-1';
          hdr.textContent = 'Existing owner found with this phone:';
          card.appendChild(hdr);

          matches.forEach(function (m) {
            var row = document.createElement('div');
            row.className = 'd-flex justify-content-between align-items-center gap-2 py-1';
            var info = document.createElement('span');
            info.textContent = m.text + ' (' + m.phone + ')';
            var btn = document.createElement('button');
            btn.type = 'button';
            btn.className = 'btn btn-sm btn-outline-primary py-0 px-2';
            btn.textContent = 'Use this owner';
            btn.addEventListener('click', function () {
              if (state.mode === 'owner') {
                selectResultAndClose({ id: m.id, text: m.text + ' (' + m.phone + ')', sub: m.sub || '' }, 'Existing owner selected');
              } else {
                setExistingOwner(m.id, m.text + ' (' + m.phone + ')');
                petNameInput.focus();
              }
            });
            row.appendChild(info);
            row.appendChild(btn);
            card.appendChild(row);
          });
          dupBox.appendChild(card);
          dupBox.classList.remove('d-none');
        })
        .catch(function () {});
    }, 280);
  });

  function showToast(msg) {
    var toastEl = document.getElementById('quickRegisterToast');
    var bodyEl = document.getElementById('quickRegisterToastBody');
    if (toastEl && bodyEl) {
      bodyEl.textContent = msg;
      bootstrap.Toast.getOrCreateInstance(toastEl, { delay: 3000 }).show();
    }
  }

  function focusNextField(selectEl) {
    if (!selectEl) return;
    var parentForm = selectEl.closest('form');
    if (!parentForm) return;
    var focusables = Array.from(parentForm.querySelectorAll('input:not([type="hidden"]), select, textarea, button[type="submit"]'))
      .filter(function (el) { return !el.disabled && el.offsetParent !== null; });
    var idx = focusables.indexOf(selectEl);
    for (var i = idx + 1; i < focusables.length; i++) {
      var candidate = focusables[i];
      if (candidate._tomSelect && candidate._tomSelect.control_input) {
        candidate._tomSelect.control_input.focus();
        return;
      }
      if (!candidate.classList.contains('tomselected')) {
        candidate.focus();
        return;
      }
    }
  }

  function selectResultAndClose(item, toastMsg) {
    var target = state.targetSelect;
    if (target) {
      if (target._tomSelect) {
        target._tomSelect.addOption(item);
        target._tomSelect.setValue(String(item.id));
      } else {
        var opt = new Option(item.text, item.id, true, true);
        target.add(opt);
        target.value = item.id;
      }
      target.classList.remove('is-invalid');
    }
    offcanvas.hide();
    showToast(toastMsg || 'Registered & selected!');
    setTimeout(function () {
      focusNextField(target);
    }, 220);
  }

  function setLoading(isLoading) {
    submitBtn.disabled = isLoading;
    submitBtn.querySelector('.qr-btn-label').classList.toggle('d-none', isLoading);
    submitBtn.querySelector('.qr-btn-spinner').classList.toggle('d-none', !isLoading);
  }

  form.addEventListener('submit', function (e) {
    e.preventDefault();
    if (submitBtn.disabled) return;
    clearErrors();
    setLoading(true);

    var nextUrl = encodeURIComponent(window.location.pathname + window.location.search);
    var endpoint = state.mode === 'owner' ? '/owners/quick-create' : '/pets/quick-create';
    var payload;

    if (state.mode === 'owner') {
      payload = {
        first_name: firstNameInput.value.trim(),
        last_name: lastNameInput.value.trim(),
        phone: phoneInput.value.trim(),
        confirm_duplicate: state.confirmDuplicate,
      };
    } else {
      payload = {
        owner_id: existingOwnerId.value ? Number(existingOwnerId.value) : null,
        owner: existingOwnerId.value ? null : {
          first_name: firstNameInput.value.trim(),
          last_name: lastNameInput.value.trim(),
          phone: phoneInput.value.trim(),
        },
        pet: {
          name: petNameInput.value.trim(),
          species_id: speciesSelect.value ? Number(speciesSelect.value) : null,
          breed_id: breedSelect.value ? Number(breedSelect.value) : null,
          gender: genderSelect.value || 'Male',
        },
        confirm_duplicate: state.confirmDuplicate,
      };
    }

    fetch(endpoint, {
      method: 'POST',
      credentials: 'same-origin',
      headers: {
        'Content-Type': 'application/json',
        'X-CSRFToken': getCsrfToken(),
      },
      body: JSON.stringify(payload),
    })
      .then(function (resp) {
        return resp.json().then(function (data) {
          return { status: resp.status, data: data };
        });
      })
      .then(function (res) {
        setLoading(false);
        if (res.data && res.data.ok) {
          if (state.mode === 'owner') {
            selectResultAndClose(res.data.owner, 'Owner registered & selected');
          } else {
            selectResultAndClose(res.data.pet, 'Patient registered & selected');
          }
          return;
        }

        var errs = (res.data && res.data.errors) || {};
        if (errs['owner.phone'] || errs.phone) {
          showFieldError(phoneInput, 'qrErrOwnerPhone', (errs['owner.phone'] || errs.phone)[0]);
        }
        if (errs['owner.first_name'] || errs.first_name) {
          showFieldError(firstNameInput, 'qrErrOwnerFirstName', (errs['owner.first_name'] || errs.first_name)[0]);
        }
        if (errs['owner.last_name'] || errs.last_name) {
          showFieldError(lastNameInput, 'qrErrOwnerLastName', (errs['owner.last_name'] || errs.last_name)[0]);
        }
        if (errs['pet.name']) {
          showFieldError(petNameInput, 'qrErrPetName', errs['pet.name'][0]);
        }
        if (errs['pet.species_id']) {
          showFieldError(speciesSelect, 'qrErrPetSpecies', errs['pet.species_id'][0]);
        }
        if (errs['pet.breed_id']) {
          showFieldError(breedSelect, 'qrErrPetBreed', errs['pet.breed_id'][0]);
        }
        if (Object.keys(errs).length === 0) {
          globalErr.textContent = 'Could not save record. Please check your inputs.';
          globalErr.classList.remove('d-none');
        }
      })
      .catch(function () {
        setLoading(false);
        globalErr.textContent = 'Network error. Please try again.';
        globalErr.classList.remove('d-none');
      });
  });

  function openQuickRegister(opts) {
    opts = opts || {};
    state.mode = opts.mode === 'owner' ? 'owner' : 'pet';
    state.targetSelect = opts.targetSelect || null;
    state.confirmDuplicate = false;

    form.reset();
    clearErrors();
    clearExistingOwner();
    dupBox.classList.add('d-none');
    dupBox.innerHTML = '';

    var nextParam = encodeURIComponent(window.location.pathname + window.location.search);
    if (state.mode === 'owner') {
      titleEl.textContent = 'Quick Register Owner';
      subtitleEl.textContent = 'Create a pet owner without leaving this form';
      petSection.classList.add('d-none');
      fullFormLink.href = '/owners/new?next=' + nextParam;
      if (opts.prefillText) {
        var parts = opts.prefillText.trim().split(/\s+/);
        firstNameInput.value = parts[0] || '';
        lastNameInput.value = parts.slice(1).join(' ');
      }
    } else {
      titleEl.textContent = 'Quick Register Patient';
      subtitleEl.textContent = 'Add owner & pet without leaving this form';
      petSection.classList.remove('d-none');
      fullFormLink.href = '/pets/new?next=' + nextParam;
      if (opts.ownerId) {
        setExistingOwner(opts.ownerId, opts.ownerLabel || ('Owner #' + opts.ownerId));
      }
      if (opts.prefillText) {
        petNameInput.value = opts.prefillText.trim();
      }
      loadSpecies().then(function () {
        loadBreeds(speciesSelect.value);
      });
    }

    offcanvas.show();
    setTimeout(function () {
      if (opts.ownerId) {
        petNameInput.focus();
      } else {
        phoneInput.focus();
      }
    }, 250);
  }

  // Bind any [data-quick-register-trigger] buttons
  document.addEventListener('click', function (e) {
    var trigger = e.target.closest('[data-quick-register-trigger]');
    if (!trigger) return;
    e.preventDefault();
    var mode = trigger.getAttribute('data-quick-register-trigger') || 'pet';
    var targetSelector = trigger.getAttribute('data-quick-register-target');
    var targetSelect = targetSelector ? document.querySelector(targetSelector) : null;
    var ownerId = trigger.getAttribute('data-quick-register-owner-id');
    var ownerLabel = trigger.getAttribute('data-quick-register-owner-label');
    var prefillText = trigger.getAttribute('data-quick-register-prefill');
    openQuickRegister({
      mode: mode,
      targetSelect: targetSelect,
      ownerId: ownerId ? Number(ownerId) : null,
      ownerLabel: ownerLabel || '',
      prefillText: prefillText || '',
    });
  });

  window.PetCareQuickRegister = {
    open: openQuickRegister,
  };
})();
