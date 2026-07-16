'use strict';

const BOOKING_ENDPOINT = '/send_booking.php';

const translations = {
    ru: {
        page_title: "Юлия Турбасова — психолог",
        logo: "Турбасова Юлия",
        nav_about: "Обо мне",
        nav_methods: "Методы",
        nav_pricing: "Цены",
        nav_contacts: "Контакты",
        nav_booking: "Запись",
        hero_img_alt: "Юлия Турбасова",
        hero_title: "Юлия Турбасова — психолог.",
        hero_subtitle: "Мне важно, чтобы рядом со мной вам было спокойно и безопасно. Я не оцениваю, не тороплю и не навязываю готовых ответов — мы разбираемся вместе, в вашем темпе.",
        hero_text: "В работе опираюсь на научные подходы, но главное для меня — это живой контакт и ваше состояние. Помогаю находить опоры внутри себя, лучше понимать свои чувства и постепенно выстраивать жизнь, в которой вам будет легче дышать.<br><br>Работаю онлайн по всему миру.",
        education_title: "Образование",
        education_intro: "Постоянно учусь и повышаю квалификацию.",
        education_base: "Саратовский государственный университет имени Н. Г. Чернышевского (СГУ), факультет психологии.",
        education_mupp: "Международный университет профессиональной переподготовки (МУПП) «психолог консультант»",
        education_additional: "Регулярные супервизии и профильные курсы (в работе — подходы КПТ и гештальт-терапии).",
        hero_cta: "Записаться на консультацию",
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
        price1_title: "Диагностическая консультация",
        price1_duration: "60 минут",
        price1_price: "1000 ₽",
        price1_text: "Первая встреча: знакомимся, обсуждаем запрос и поймём, подходим ли мы друг другу.",
        price2_title: "Регулярные сессии",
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
        contact_vk: "Написать в ВКонтакте",
        contact_bot: "Записаться через бот",
        contact_avito: "Написать на Авито",
        contacts_legal: "Связываясь со мной, вы принимаете политику конфиденциальности, соглашаетесь на обработку данных и условия оферты.",
        contacts_response: "Отвечаю в течение дня",
        contacts_format: "Консультации проходят только онлайн — видеозвонок в удобном для вас мессенджере. Из любой страны и города, из любой точки мира.",
        channels_title: "Каналы",
        channels_subtitle: "Полезные материалы и анонсы в моих каналах — подписывайтесь, чтобы быть в курсе.",
        channel_tg: "Telegram-канал",
        channel_vk: "VK-группа",
        channels_invite: "Подписывайтесь на мои каналы, чтобы получать полезные статьи, анонсы событий и многое другое.",
        booking_title: "Онлайн-запись",
        booking_subtitle: "Выберите удобную дату и время для консультации. Занятые слоты отмечены — ваши данные конфиденциальны.",
        booking_select_date: "Выберите дату, чтобы увидеть доступное время",
        booking_name: "Имя",
        booking_name_placeholder: "Ваше имя",
        booking_surname: "Фамилия",
        booking_surname_placeholder: "Ваша фамилия",
        booking_phone: "Телефон",
        booking_phone_placeholder: "+7...",
        booking_social: "Ссылка на соцсеть",
        booking_social_placeholder: "@username или ссылка",
        booking_hint: "Заполните хотя бы одно из полей: Телефон или Ссылка на соцсеть.",
        booking_submit: "Подтвердить запись",
        booking_success: "Запись подтверждена! Мы свяжемся с вами в ближайшее время.",
        booking_error: "Не удалось отправить заявку. Пожалуйста, свяжитесь с нами напрямую через Telegram или другие каналы.",
        booking_selected: "Вы выбрали: {date} в {time}",
        booking_slots_title: "Доступное время:",
        booking_fully_booked: "На эту дату все слоты заняты. Выберите другой день.",
        calendar_months: "Январь,Февраль,Март,Апрель,Май,Июнь,Июль,Август,Сентябрь,Октябрь,Ноябрь,Декабрь",
        calendar_days: "Пн,Вт,Ср,Чт,Пт,Сб,Вс",
        footer: "©2026<br>Индивидуальные онлайн-консультации. С любовью к делу.",
        footer_terms: "Условия использования сайта",
        footer_privacy: "Политика обработки персональных данных",
        footer_consent: "Согласие на обработку персональных данных",
        booking_required_name: "Пожалуйста, укажите имя.",
        booking_required_contact: "Заполните телефон или ссылку на соцсеть."
    },
    en: {
        page_title: "Julia Turbasova — psychologist",
        logo: "Julia Turbasova",
        nav_about: "About",
        nav_methods: "Methods",
        nav_pricing: "Pricing",
        nav_contacts: "Contacts",
        nav_booking: "Booking",
        hero_img_alt: "Julia Turbasova",
        hero_title: "Julia Turbasova — psychologist.",
        hero_subtitle: "It's important to me that you feel calm and safe with me. I don't judge, I don't rush, and I don't impose ready-made answers — we figure things out together, at your pace.",
        hero_text: "In my work, I rely on scientific approaches, but what matters most to me is genuine connection and your well-being. I help you find inner anchors, better understand your feelings, and gradually build a life where you can breathe easier.<br><br>I work online worldwide.",
        education_title: "Education",
        education_intro: "I am constantly learning and improving — a good psychologist has no right to stand still.",
        education_base: "Basic education: Saratov State University (SSU), Faculty of Psychology.",
        education_mupp: "International University of Professional Retraining (MUPP) \"counseling psychologist\"",
        education_additional: "Regular supervisions and specialized courses (in progress – CBT and Gestalt therapy approaches).",
        hero_cta: "Book a consultation",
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
        price1_title: "Diagnostic consultation",
        price1_duration: "60 minutes",
        price1_price: "1000 RUB",
        price1_text: "First meeting: we get acquainted, discuss your request, and see if we're a good fit.",
        price2_title: "Regular sessions",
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
        contact_avito: "Write on Avito",
        contacts_legal: "By contacting me, you accept the privacy policy, consent to data processing, and agree to the public offer.",
        contacts_response: "I respond within a day",
        contacts_format: "Sessions are online only — video call in your preferred messenger. From any country and city, anywhere in the world.",
        channels_title: "Channels",
        channels_subtitle: "Useful materials and updates in my channels — subscribe to stay informed.",
        channel_tg: "Telegram channel",
        channel_vk: "VK group",
        channels_invite: "Subscribe to my channels for helpful articles, event announcements, and more.",
        booking_title: "Online Booking",
        booking_subtitle: "Choose a convenient date and time for your consultation. Occupied slots are marked — your data remains confidential.",
        booking_select_date: "Select a date to see available time slots",
        booking_name: "Name",
        booking_name_placeholder: "Your name",
        booking_surname: "Surname",
        booking_surname_placeholder: "Your surname",
        booking_phone: "Phone",
        booking_phone_placeholder: "+7...",
        booking_social: "Social media link",
        booking_social_placeholder: "@username or link",
        booking_hint: "Fill in at least one: Phone or Social media link.",
        booking_submit: "Confirm booking",
        booking_success: "Your booking has been confirmed! We will contact you shortly.",
        booking_error: "Failed to send request. Please contact us directly via Telegram or other channels.",
        booking_selected: "You selected: {date} at {time}",
        booking_slots_title: "Available time slots:",
        booking_fully_booked: "All slots for this date are booked. Please choose another day.",
        calendar_months: "January,February,March,April,May,June,July,August,September,October,November,December",
        calendar_days: "Mon,Tue,Wed,Thu,Fri,Sat,Sun",
        footer: "©2026<br>Individual online consultations. With love for what I do.",
        footer_terms: "Terms of use",
        footer_privacy: "Privacy policy",
        footer_consent: "Consent to data processing",
        booking_required_name: "Please enter your name.",
        booking_required_contact: "Fill in your phone or social media link."
    }
};

let currentLang = 'ru';
const TIME_SLOTS = ['9:00', '10:00', '11:00', '12:00', '13:00', '14:00', '15:00', '16:00', '17:00', '18:00'];
const STORAGE_KEY = 'booking_data';
const MAX_BOOKING_DAYS = 60;

function getBookings() {
    try {
        const data = localStorage.getItem(STORAGE_KEY);
        return data ? JSON.parse(data) : {};
    } catch (e) {
        return {};
    }
}

function saveBookings(bookings) {
    try {
        localStorage.setItem(STORAGE_KEY, JSON.stringify(bookings));
    } catch (e) {}
}

function formatDateKey(year, month, day) {
    const m = String(month + 1).padStart(2, '0');
    const d = String(day).padStart(2, '0');
    return `${year}-${m}-${d}`;
}

function parseDateKey(key) {
    const [y, m, d] = key.split('-').map(Number);
    return { year: y, month: m - 1, day: d };
}

function getCalendarDays(year, month) {
    const firstDay = new Date(year, month, 1);
    const lastDay = new Date(year, month + 1, 0);
    const daysInMonth = lastDay.getDate();
    let startDayOfWeek = firstDay.getDay();
    if (startDayOfWeek === 0) startDayOfWeek = 7;
    startDayOfWeek -= 1;
    const days = [];
    for (let i = 0; i < startDayOfWeek; i++) {
        days.push(null);
    }
    for (let d = 1; d <= daysInMonth; d++) {
        days.push(d);
    }
    return days;
}

function renderCalendar(year, month, selectedDateKey) {
    const calendar = document.getElementById('bookingCalendar');
    if (!calendar) return;
    const monthsArr = translations[currentLang].calendar_months.split(',');
    const daysArr = translations[currentLang].calendar_days.split(',');
    const today = new Date();
    const todayKey = formatDateKey(today.getFullYear(), today.getMonth(), today.getDate());
    const bookings = getBookings();
    const days = getCalendarDays(year, month);
    const minDate = new Date(today.getFullYear(), today.getMonth(), today.getDate());
    const maxDate = new Date(today.getFullYear(), today.getMonth(), today.getDate() + MAX_BOOKING_DAYS);

    let html = '<div class="booking__calendar-header">';
    html += `<button class="booking__calendar-nav" id="calPrev" aria-label="Previous month">&larr;</button>`;
    html += `<span class="booking__calendar-title">${monthsArr[month]} ${year}</span>`;
    html += `<button class="booking__calendar-nav" id="calNext" aria-label="Next month">&rarr;</button>`;
    html += '</div>';
    html += '<div class="booking__calendar-days">';
    daysArr.forEach(d => {
        html += `<span class="booking__calendar-day-name">${d}</span>`;
    });
    html += '</div>';
    html += '<div class="booking__calendar-grid">';

    days.forEach(day => {
        if (day === null) {
            html += '<span class="booking__calendar-cell booking__calendar-cell--empty"></span>';
        } else {
            const dateKey = formatDateKey(year, month, day);
            const cellDate = new Date(year, month, day);
            const isPast = cellDate < new Date(today.getFullYear(), today.getMonth(), today.getDate());
            const isBeyondMax = cellDate > maxDate;
            const isToday = dateKey === todayKey;
            const isSelected = dateKey === selectedDateKey;
            const dayBookings = bookings[dateKey] || {};
            const bookedCount = Object.keys(dayBookings).length;
            const isFullyBooked = bookedCount >= TIME_SLOTS.length;
            const hasBookings = bookedCount > 0 && !isFullyBooked;
            const disabled = isPast || isBeyondMax || isFullyBooked;

            let cls = 'booking__calendar-cell';
            if (isPast) cls += ' booking__calendar-cell--past';
            if (isBeyondMax && !isPast) cls += ' booking__calendar-cell--disabled';
            if (isToday) cls += ' booking__calendar-cell--today';
            if (isSelected) cls += ' booking__calendar-cell--selected';
            if (hasBookings && !isFullyBooked) cls += ' booking__calendar-cell--has-bookings';
            if (isFullyBooked && !isPast && !isBeyondMax) cls += ' booking__calendar-cell--disabled';

            const clickable = !disabled && !isPast && !isBeyondMax;
            html += `<span class="${cls}" data-date-key="${dateKey}" ${clickable ? '' : 'aria-disabled="true"'}>${day}</span>`;
        }
    });

    html += '</div>';
    calendar.innerHTML = html;

    const prevBtn = document.getElementById('calPrev');
    const nextBtn = document.getElementById('calNext');
    if (prevBtn) {
        const prevMonth = new Date(year, month - 1, 1);
        const prevMaxDate = new Date(today.getFullYear(), today.getMonth(), today.getDate() - 1);
        if (prevMonth < new Date(today.getFullYear(), today.getMonth(), 1) && prevMonth.getMonth() !== today.getMonth()) {
            if (new Date(prevMonth.getFullYear(), prevMonth.getMonth() + 1, 0) < minDate) {
                prevBtn.disabled = true;
            }
        }
        prevBtn.addEventListener('click', () => {
            let newMonth = month - 1;
            let newYear = year;
            if (newMonth < 0) { newMonth = 11; newYear--; }
            if (newYear > today.getFullYear() || (newYear === today.getFullYear() && newMonth >= today.getMonth())) {
                renderCalendar(newYear, newMonth, selectedDateKey);
            } else {
                renderCalendar(today.getFullYear(), today.getMonth(), selectedDateKey);
            }
        });
    }
    if (nextBtn) {
        const nextMonthDate = new Date(year, month + 1, 1);
        if (nextMonthDate > maxDate) {
            nextBtn.disabled = true;
        }
        nextBtn.addEventListener('click', () => {
            let newMonth = month + 1;
            let newYear = year;
            if (newMonth > 11) { newMonth = 0; newYear++; }
            const checkDate = new Date(newYear, newMonth, 1);
            if (checkDate <= maxDate) {
                renderCalendar(newYear, newMonth, selectedDateKey);
            }
        });
    }

    const cells = calendar.querySelectorAll('.booking__calendar-cell[data-date-key]');
    cells.forEach(cell => {
        if (cell.hasAttribute('aria-disabled')) return;
        cell.addEventListener('click', () => {
            const dk = cell.getAttribute('data-date-key');
            renderCalendar(year, month, dk);
            renderTimeSlots(dk);
        });
    });
}

function renderTimeSlots(dateKey) {
    const slotsContainer = document.getElementById('bookingSlots');
    const form = document.getElementById('bookingForm');
    const success = document.getElementById('bookingSuccess');
    const error = document.getElementById('bookingError');
    if (!slotsContainer || !form || !success || !error) return;
    success.style.display = 'none';
    error.style.display = 'none';
    form.style.display = 'none';
    const bookings = getBookings();
    const dayBookings = bookings[dateKey] || {};
    const bookedSlots = Object.keys(dayBookings);
    const allBooked = bookedSlots.length >= TIME_SLOTS.length;

    if (allBooked) {
        slotsContainer.innerHTML = `<p class="booking__placeholder">${translations[currentLang].booking_fully_booked}</p>`;
        return;
    }

    const parsed = parseDateKey(dateKey);
    const monthsArr = translations[currentLang].calendar_months.split(',');
    const dateDisplay = `${parsed.day} ${monthsArr[parsed.month]} ${parsed.year}`;

    let html = `<p class="booking__slots-title">${translations[currentLang].booking_slots_title}</p>`;
    html += '<div class="booking__slots-grid">';
    TIME_SLOTS.forEach(slot => {
        const isOccupied = bookedSlots.includes(slot);
        const cls = isOccupied ? 'booking__slot booking__slot--occupied' : 'booking__slot';
        html += `<span class="${cls}" data-slot="${slot}" ${isOccupied ? 'aria-disabled="true"' : ''}>${slot}</span>`;
    });
    html += '</div>';
    slotsContainer.innerHTML = html;

    const slotEls = slotsContainer.querySelectorAll('.booking__slot:not(.booking__slot--occupied)');
    slotEls.forEach(el => {
        el.addEventListener('click', () => {
            slotEls.forEach(s => s.classList.remove('booking__slot--selected'));
            el.classList.add('booking__slot--selected');
            showBookingForm(dateKey, el.getAttribute('data-slot'), dateDisplay);
        });
    });
}

function showBookingForm(dateKey, timeSlot, dateDisplay) {
    const form = document.getElementById('bookingForm');
    const success = document.getElementById('bookingSuccess');
    const error = document.getElementById('bookingError');
    const selectedInfo = document.getElementById('bookingSelectedInfo');
    if (!form || !success || !error || !selectedInfo) return;
    success.style.display = 'none';
    error.style.display = 'none';
    form.style.display = 'block';
    const selectedText = translations[currentLang].booking_selected.replace('{date}', dateDisplay).replace('{time}', timeSlot);
    selectedInfo.textContent = selectedText;
    form.setAttribute('data-date-key', dateKey);
    form.setAttribute('data-time-slot', timeSlot);
    document.getElementById('bookingName').value = '';
    document.getElementById('bookingSurname').value = '';
    document.getElementById('bookingPhone').value = '';
    document.getElementById('bookingSocial').value = '';
}

async function sendBookingToServer(dateKey, timeSlot, name, surname, phone, social) {
    const payload = {
        dateKey,
        timeSlot,
        name,
        surname,
        phone,
        social,
        lang: currentLang
    };
    try {
        const response = await fetch(BOOKING_ENDPOINT, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(payload)
        });
        const data = await response.json();
        return data.success;
    } catch (e) {
        return false;
    }
}

function initBookingForm() {
    const form = document.getElementById('bookingForm');
    if (!form) return;
    form.addEventListener('submit', async function(e) {
        e.preventDefault();
        const dateKey = form.getAttribute('data-date-key');
        const timeSlot = form.getAttribute('data-time-slot');
        const name = document.getElementById('bookingName').value.trim();
        const surname = document.getElementById('bookingSurname').value.trim();
        const phone = document.getElementById('bookingPhone').value.trim();
        const social = document.getElementById('bookingSocial').value.trim();

        if (!dateKey || !timeSlot || !name) {
            alert(translations[currentLang].booking_required_name);
            return;
        }
        if (!phone && !social) {
            alert(translations[currentLang].booking_required_contact);
            return;
        }

        const bookings = getBookings();
        if (!bookings[dateKey]) bookings[dateKey] = {};
        if (bookings[dateKey][timeSlot]) return;

        const sent = await sendBookingToServer(dateKey, timeSlot, name, surname, phone, social);
        if (!sent) {
            const errorEl = document.getElementById('bookingError');
            const successEl = document.getElementById('bookingSuccess');
            if (errorEl && successEl) {
                form.style.display = 'none';
                successEl.style.display = 'none';
                errorEl.style.display = 'block';
                document.getElementById('bookingSlots').innerHTML = '';
                setTimeout(() => {
                    errorEl.style.display = 'none';
                    document.getElementById('bookingSlots').innerHTML = `<p class="booking__placeholder">${translations[currentLang].booking_select_date}</p>`;
                    const today = new Date();
                    renderCalendar(today.getFullYear(), today.getMonth(), null);
                }, 5000);
            }
            return;
        }

        bookings[dateKey][timeSlot] = { name, surname, phone, social };
        saveBookings(bookings);

        form.style.display = 'none';
        document.getElementById('bookingSlots').innerHTML = '';
        const success = document.getElementById('bookingSuccess');
        const error = document.getElementById('bookingError');
        if (success) success.style.display = 'block';
        if (error) error.style.display = 'none';
        const parsed = parseDateKey(dateKey);
        renderCalendar(parsed.year, parsed.month, dateKey);
        setTimeout(() => {
            if (success) success.style.display = 'none';
            document.getElementById('bookingSlots').innerHTML = `<p class="booking__placeholder">${translations[currentLang].booking_select_date}</p>`;
            const today = new Date();
            renderCalendar(today.getFullYear(), today.getMonth(), null);
        }, 4000);
    });
}

function applyLanguage(lang) {
    currentLang = lang;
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
    document.querySelectorAll('[data-i18n-placeholder]').forEach(el => {
        const key = el.getAttribute('data-i18n-placeholder');
        if (translations[lang] && translations[lang][key]) {
            el.setAttribute('placeholder', translations[lang][key]);
        }
    });
    const langSwitcher = document.getElementById('langSwitcher');
    if (langSwitcher) {
        langSwitcher.classList.remove('lang-switcher--ru', 'lang-switcher--en');
        langSwitcher.classList.add(`lang-switcher--${lang}`);
    }
    localStorage.setItem('lang', lang);
    const today = new Date();
    const selectedCell = document.querySelector('.booking__calendar-cell--selected');
    const selectedDateKey = selectedCell ? selectedCell.getAttribute('data-date-key') : null;
    renderCalendar(today.getFullYear(), today.getMonth(), selectedDateKey);
    if (selectedDateKey) {
        renderTimeSlots(selectedDateKey);
    }
}

function initDemoBookings() {
    const bookings = getBookings();
    if (Object.keys(bookings).length > 0) return;
    const today = new Date();
    const demos = {};
    const demoSlots = [
        { offset: 2, slots: ['10:00', '14:00'] },
        { offset: 3, slots: ['11:00'] },
        { offset: 5, slots: ['9:00', '13:00', '17:00'] },
        { offset: 7, slots: ['15:00', '16:00'] },
        { offset: 10, slots: ['10:00', '11:00', '14:00'] },
        { offset: 14, slots: ['12:00'] },
    ];
    demoSlots.forEach(demo => {
        const d = new Date(today.getFullYear(), today.getMonth(), today.getDate() + demo.offset);
        const key = formatDateKey(d.getFullYear(), d.getMonth(), d.getDate());
        demos[key] = {};
        demo.slots.forEach(slot => {
            demos[key][slot] = { name: '—', surname: '—', phone: '', social: '' };
        });
    });
    saveBookings(demos);
}

document.addEventListener('DOMContentLoaded', () => {
    initDemoBookings();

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

    const elementsToAnimate = document.querySelectorAll('.card, .hero__figure, .hero__content, .section-title, .section-subtitle, .education, .methods__note, .pricing__note, .pricing__image, .contacts__buttons, .contacts__response, .contacts__format, .booking__calendar-wrapper, .booking__form-wrapper');
    elementsToAnimate.forEach(el => {
        el.classList.add('fade-up');
        observer.observe(el);
    });

    const today = new Date();
    renderCalendar(today.getFullYear(), today.getMonth(), null);
    initBookingForm();
});