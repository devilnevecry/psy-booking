// Файл: js/script.js
'use strict';

const translations = {
    ru: {
        page_title: "Talk2U",
        logo: "Talk2U - забота о себе",
        nav_about: "Обо мне",
        nav_methods: "Методы",
        nav_pricing: "Цены",
        nav_contacts: "Контакты",
        hero_img_alt: "Юлия Турбасова",
        hero_title: "Юлия Турбасова — психолог, с которым можно быть настоящей",
        hero_subtitle: "Вы перестаете бояться своих эмоций и начинаете управлять жизнью",
        hero_text: "Я не просто слушаю и киваю. Я бережно, но настойчиво помогаю вам распутать внутренние узлы, найти опоры и выстроить собственную траекторию — без навязанных шаблонов. Работаю только индивидуально и строго онлайн, чтобы вы чувствовали себя в безопасном пространстве своего дома.",
        education_title: "Образование",
        education_intro: "Постоянно учусь и повышаю квалификацию — потому что хороший психолог не имеет права стоять на месте.",
        education_base: "Базовое образование: Саратовский государственный университет имени Н. Г. Чернышевского (СГУ), факультет психологии.",
        education_additional: "Базовое образование: Саратовский государственный университет имени Н. Г. Чернышевского (СГУ), факультет психологии.",
        hero_cta: "Записаться на консультацию",
        hero_legal: "Нажимая кнопку, вы соглашаетесь с политикой конфиденциальности, даёте согласие на обработку персональных данных и принимаете условия публичной оферты.",
        methods_title: "Не просто разговор по душам",
        methods_subtitle: "Я использую научно обоснованные подходы, которые дают ощутимые изменения, а не временное облегчение",
        method1_title: "Когнитивно-поведенческая терапия (КПТ)",
        method1_text: "Научимся замечать автоматические мысли, запускающие тревогу и апатию, и заменять их на конструктивные.",
        method2_title: "Экзистенциальный подход",
        method2_text: "Помогу найти собственные смыслы и опоры, особенно в периоды кризисов.",
        method3_title: "Техники осознанности (mindfulness)",
        method3_text: "Снизим фоновую тревогу через простые практики присутствия.",
        method4_title: "Арт-терапевтические элементы",
        method4_text: "Мягкая проработка через творчество, даже если вы не умеете рисовать.",
        methods_note: "Все техники адаптированы под онлайн-формат и только для индивидуальной работы.",
        pricing_title: "Честная стоимость без допродаж",
        pricing_intro: "Никаких пакетов и «выгодных» предложений с подвохом. Я не продаю оптовые сессии, потому что уважаю ваше право решать, сколько встреч вам нужно. Вы платите только за то, что используете — с полным фокусом на вашу задачу.",
        price1_title: "Знакомство",
        price1_duration: "60 минут",
        price1_price: "1000 ₽",
        price1_text: "Первая встреча: знакомимся, обсуждаем запрос и поймём, подходим ли мы друг другу.",
        price2_title: "Разовая консультация",
        price2_duration: "60 минут",
        price2_price: "1500 ₽",
        price2_text: "Для точечного разбора конкретной ситуации или когда нужна свежая опора.",
        price3_title: "Расширенная сессия",
        price3_duration: "80 минут",
        price3_price: "2000 ₽",
        price3_text: "Глубокое погружение в сложные запросы без оглядки на часы.",
        price_badge: "Чаще всего выбирают",
        pricing_note: "Оплата после сессии.",
        contacts_title: "Напишите мне — чтобы начать",
        contacts_subtitle: "Удобные способы связи — без нервов и долгих ожиданий.",
        contact_tg: "Написать в Telegram",
        contact_vk: "Написать ВКонтакте",
        contact_bot: "Записаться через бот",
        contact_avito: "Авито",
        contact_channel: "Telegram-канал",
        contacts_legal: "Связываясь со мной, вы принимаете политику конфиденциальности, соглашаетесь на обработку данных и условия оферты.",
        contacts_response: "Отвечаю в течение дня",
        contacts_format: "Консультации проходят только онлайн — видеозвонок в удобном для вас мессенджере. Из любой страны и города, из любой точки мира.",
        footer: "Talk2U. ©2026<br>Индивидуальные онлайн-консультации. С любовью к делу.",
        footer_privacy: "Политика конфиденциальности",
        footer_consent: "Согласие на обработку данных",
        footer_offer: "Публичная оферта"
    },
    en: {
        page_title: "Talk2U",
        logo: "Talk2U - care for yourself",
        nav_about: "About",
        nav_methods: "Methods",
        nav_pricing: "Pricing",
        nav_contacts: "Contacts",
        hero_img_alt: "Julia Turbasova",
        hero_title: "Julia Turbasova — a psychologist you can be real with",
        hero_subtitle: "Stop fearing your emotions and start managing your life",
        hero_text: "I don't just listen and nod. I carefully but persistently help you untangle inner knots, find your footing, and build your own path — without imposed templates. I work only individually and strictly online, so you feel safe in your own home.",
        education_title: "Education",
        education_intro: "I am constantly learning and improving — a good psychologist has no right to stand still.",
        education_base: "Basic education: Saratov State University (SSU), Faculty of Psychology.",
        education_additional: "Basic education: Saratov State University (SSU), Faculty of Psychology.",
        hero_cta: "Book a consultation",
        hero_legal: "By clicking, you agree to the privacy policy, consent to data processing, and accept the public offer terms.",
        methods_title: "Not just heart-to-heart talk",
        methods_subtitle: "I use science-based approaches that bring tangible change, not temporary relief",
        method1_title: "Cognitive Behavioral Therapy (CBT)",
        method1_text: "Learn to notice automatic thoughts that trigger anxiety and apathy, and replace them with constructive ones.",
        method2_title: "Existential approach",
        method2_text: "I will help you find your own meanings and anchors, especially during crises.",
        method3_title: "Mindfulness techniques",
        method3_text: "Reduce background anxiety through simple practices of presence.",
        method4_title: "Art therapy elements",
        method4_text: "Gentle processing through creativity, even if you can't draw.",
        methods_note: "All techniques are adapted for online work and individual sessions only.",
        pricing_title: "Honest pricing without upsells",
        pricing_intro: "No packages or tricky \"deals\". I don't sell bulk sessions because I respect your right to decide how many meetings you need. You pay only for what you use — with full focus on your needs.",
        price1_title: "Getting to know each other",
        price1_duration: "60 minutes",
        price1_price: "1000 RUB",
        price1_text: "First meeting: we get acquainted, discuss your request, and see if we’re a good fit.",
        price2_title: "Single consultation",
        price2_duration: "60 minutes",
        price2_price: "1500 RUB",
        price2_text: "For a focused look at a specific situation or when you need a fresh perspective.",
        price3_title: "Extended session",
        price3_duration: "80 minutes",
        price3_price: "2000 RUB",
        price3_text: "Deep dive into complex issues without watching the clock.",
        price_badge: "Most popular",
        pricing_note: "Payment after the session.",
        contacts_title: "Write to me — to get started",
        contacts_subtitle: "Convenient ways to connect — without stress or long waits.",
        contact_tg: "Write on Telegram",
        contact_vk: "Write on VK",
        contact_bot: "Book via bot",
        contact_avito: "Avito",
        contact_channel: "Telegram channel",
        contacts_legal: "By contacting me, you accept the privacy policy, consent to data processing, and agree to the public offer.",
        contacts_response: "I respond within a day",
        contacts_format: "Sessions are online only — video call in your preferred messenger. From any country and city, anywhere in the world.",
        footer: "Talk2U. ©2026<br>Individual online consultations. With love for what I do.",
        footer_privacy: "Privacy policy",
        footer_consent: "Data processing consent",
        footer_offer: "Public offer"
    }
};

function applyLanguage(lang) {
    document.documentElement.lang = lang;
    document.querySelectorAll('[data-i18n]').forEach(el => {
        const key = el.getAttribute('data-i18n');
        if (translations[lang] && translations[lang][key]) {
            el.innerHTML = translations[lang][key];
        }
    });
    document.querySelectorAll('[data-i18n-alt]').forEach(el => {
        const key = el.getAttribute('data-i18n-alt');
        if (translations[lang] && translations[lang][key]) {
            el.setAttribute('alt', translations[lang][key]);
        }
    });
    const langSwitcher = document.getElementById('langSwitcher');
    if (langSwitcher) {
        langSwitcher.classList.remove('lang-switcher--ru', 'lang-switcher--en');
        langSwitcher.classList.add(`lang-switcher--${lang}`);
    }
    localStorage.setItem('lang', lang);
}

document.addEventListener('DOMContentLoaded', () => {
    const langSwitcher = document.getElementById('langSwitcher');
    if (langSwitcher) {
        langSwitcher.addEventListener('click', (e) => {
            const option = e.target.closest('[data-lang]');
            if (!option) return;
            const lang = option.getAttribute('data-lang');
            applyLanguage(lang);
        });
    }

    const savedLang = localStorage.getItem('lang');
    const defaultLang = savedLang || 'ru';
    applyLanguage(defaultLang);

    // Mobile menu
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

    burger.addEventListener('click', (e) => {
        e.stopPropagation();
        toggleMenu();
    });

    navLinks.forEach(link => {
        link.addEventListener('click', () => {
            toggleMenu(true);
        });
    });

    document.addEventListener('click', (e) => {
        if (navMenu.classList.contains('active')) {
            const isClickInside = navMenu.contains(e.target) || burger.contains(e.target);
            if (!isClickInside) {
                toggleMenu(true);
            }
        }
    });

    document.addEventListener('keydown', (e) => {
        if (e.key === 'Escape' && navMenu.classList.contains('active')) {
            toggleMenu(true);
        }
    });

    // Smooth scroll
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

    // Intersection Observer
    const observerOptions = {
        root: null,
        rootMargin: '0px 0px -40px 0px',
        threshold: 0.1
    };
    const observer = new IntersectionObserver((entries) => {
        entries.forEach(entry => {
            if (entry.isIntersecting) {
                entry.target.classList.add('visible');
                observer.unobserve(entry.target);
            }
        });
    }, observerOptions);

    const elementsToAnimate = document.querySelectorAll('.card, .hero__figure, .hero__content, .section-title, .section-subtitle, .education, .methods__note, .pricing__note, .contacts__buttons, .contacts__response, .contacts__format');
    elementsToAnimate.forEach(el => {
        el.classList.add('fade-up');
        observer.observe(el);
    });
});