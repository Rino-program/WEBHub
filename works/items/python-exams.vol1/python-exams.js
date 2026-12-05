(function () {
    'use strict';

    const button = document.getElementById('backToTop');
    if (!button) return;

    const toggleButton = () => {
        button.classList.toggle('is-visible', window.scrollY > 600);
    };

    window.addEventListener('scroll', toggleButton, { passive: true });
    toggleButton();
})();
