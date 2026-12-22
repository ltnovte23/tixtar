// 手機版輪播邏輯
const track = document.getElementById('carouselTrack');
const dotsContainer = document.getElementById('carouselDots');
const dots = dotsContainer ? dotsContainer.children : [];
const totalCards = 3;
let currentIndex = 0;

function updateCarousel(index) {
    if (!track) return;
    currentIndex = index;
    const cardWidth = track.clientWidth;
    track.scrollTo({
        left: cardWidth * currentIndex,
        behavior: 'smooth'
    });

    // 更新圓點狀態
    for (let i = 0; i < dots.length; i++) {
        if (i === currentIndex) {
            dots[i].className = "w-2.5 h-2.5 rounded-full bg-blue-600 transition-all duration-300";
        } else {
            dots[i].className = "w-2.5 h-2.5 rounded-full bg-gray-300 transition-all duration-300";
        }
    }
}

function nextCard() {
    let next = currentIndex + 1;
    if (next >= totalCards) next = 0;
    updateCarousel(next);
}

function prevCard() {
    let prev = currentIndex - 1;
    if (prev < 0) prev = totalCards - 1;
    updateCarousel(prev);
}

// 監聽橫向滾動以同步更新圓點（針對手機版滑動）
if (track) {
    track.addEventListener('scroll', () => {
        if (window.innerWidth < 768) {
            const cardWidth = track.clientWidth;
            if (!cardWidth) return;
            const scrollLeft = track.scrollLeft;
            const index = Math.round(scrollLeft / cardWidth);
            if (index !== currentIndex && index >= 0 && index < totalCards) {
                currentIndex = index;
                for (let i = 0; i < dots.length; i++) {
                    if (i === currentIndex) {
                        dots[i].className = "w-2.5 h-2.5 rounded-full bg-blue-600 transition-all duration-300";
                    } else {
                        dots[i].className = "w-2.5 h-2.5 rounded-full bg-gray-300 transition-all duration-300";
                    }
                }
            }
        }
    });
}
