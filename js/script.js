// Файл: js/script.js
'use strict';

document.addEventListener('DOMContentLoaded', () => {
    // === МОБИЛЬНОЕ МЕНЮ ===
    const burger = document.getElementById('burger');
    const navMenu = document.getElementById('nav-menu');
    const navLinks = document.querySelectorAll('.nav__link');

    const toggleMenu = (forceClose = false) => {
        const isActive = navMenu.classList.contains('active');
        if (forceClose || isActive) {
            navMenu.classList.remove('active');
            burger.classList.remove('active');
            burger.setAttribute('aria-expanded', 'false');
        } else {
            navMenu.classList.add('active');
            burger.classList.add('active');
            burger.setAttribute('aria-expanded', 'true');
        }
    };

    // Клик по бургеру
    burger.addEventListener('click', (e) => {
        e.stopPropagation();
        toggleMenu();
    });

    // Клик по ссылкам меню — закрываем
    navLinks.forEach(link => {
        link.addEventListener('click', () => {
            toggleMenu(true);
        });
    });

    // Клик вне меню — закрываем
    document.addEventListener('click', (e) => {
        if (navMenu.classList.contains('active')) {
            const isClickInside = navMenu.contains(e.target) || burger.contains(e.target);
            if (!isClickInside) {
                toggleMenu(true);
            }
        }
    });

    // Закрытие по нажатию Escape
    document.addEventListener('keydown', (e) => {
        if (e.key === 'Escape' && navMenu.classList.contains('active')) {
            toggleMenu(true);
        }
    });

    // === ПЛАВНАЯ ПРОКРУТКА ДЛЯ ЯКОРНЫХ ССЫЛОК (помимо CSS scroll-behavior) ===
    // Дополнительно обрабатываем все якорные ссылки
    document.querySelectorAll('a[href^="#"]').forEach(anchor => {
        anchor.addEventListener('click', function(e) {
            const targetId = this.getAttribute('href');
            if (targetId === '#') return;
            const target = document.querySelector(targetId);
            if (target) {
                e.preventDefault();
                target.scrollIntoView({ behavior: 'smooth', block: 'start' });
            }
        });
    });

    // === IntersectionObserver ДЛЯ АНИМАЦИИ ПОЯВЛЕНИЯ ===
    const observerOptions = {
        root: null,
        rootMargin: '0px 0px -40px 0px',
        threshold: 0.1
    };

    const observer = new IntersectionObserver((entries) => {
        entries.forEach(entry => {
            if (entry.isIntersecting) {
                entry.target.classList.add('visible');
                // После появления перестаем наблюдать
                observer.unobserve(entry.target);
            }
        });
    }, observerOptions);

    // Наблюдаем за карточками и секциями, добавляя класс fade-up
    const elementsToAnimate = document.querySelectorAll('.card, .hero__figure, .hero__content, .section-title, .section-subtitle, .education, .methods__note, .pricing__note, .contacts__buttons, .contacts__response, .contacts__format');
    elementsToAnimate.forEach(el => {
        el.classList.add('fade-up');
        observer.observe(el);
    });
});