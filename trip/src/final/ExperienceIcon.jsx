/** Lightweight inline SVG icons for Destination Experience Cards (no photos). */

export function ExperienceIcon({ iconKey = 'compass', size = 18 }) {
  const common = {
    width: size,
    height: size,
    viewBox: '0 0 24 24',
    fill: 'none',
    stroke: 'currentColor',
    strokeWidth: 1.75,
    strokeLinecap: 'round',
    strokeLinejoin: 'round',
    'aria-hidden': 'true',
  }

  switch (iconKey) {
    case 'utensils':
      return (
        <svg {...common}>
          <path d="M4 3v7a3 3 0 0 0 6 0V3" />
          <path d="M7 3v18" />
          <path d="M16 3v18" />
          <path d="M16 3c2.5 0 4 2 4 5s-1.5 5-4 5" />
        </svg>
      )
    case 'trees':
      return (
        <svg {...common}>
          <path d="M12 3 6 12h12L12 3Z" />
          <path d="M12 9 5 18h14l-7-9Z" />
          <path d="M12 18v3" />
        </svg>
      )
    case 'sparkles':
      return (
        <svg {...common}>
          <path d="M12 3l1.8 5.2L19 10l-5.2 1.8L12 17l-1.8-5.2L5 10l5.2-1.8L12 3Z" />
          <path d="M19 3v3M20.5 4.5h-3" />
        </svg>
      )
    case 'footprints':
      return (
        <svg {...common}>
          <ellipse cx="8" cy="9" rx="2.5" ry="4" />
          <circle cx="8" cy="16" r="1.5" />
          <ellipse cx="16" cy="12" rx="2.5" ry="4" />
          <circle cx="16" cy="19" r="1.5" />
        </svg>
      )
    case 'landmark':
      return (
        <svg {...common}>
          <path d="M3 10h18" />
          <path d="M12 3 3 8h18l-9-5Z" />
          <path d="M6 10v8M10 10v8M14 10v8M18 10v8" />
          <path d="M3 20h18" />
        </svg>
      )
    case 'coffee':
      return (
        <svg {...common}>
          <path d="M5 8h11v6a5 5 0 0 1-5 5h-1a5 5 0 0 1-5-5V8Z" />
          <path d="M16 9h2a2.5 2.5 0 0 1 0 5h-2" />
          <path d="M8 4v2M12 4v2" />
        </svg>
      )
    case 'palette':
      return (
        <svg {...common}>
          <path d="M12 3a9 9 0 1 0 0 18h1.5a2.5 2.5 0 0 0 0-5H12a2 2 0 0 1 0-4h4a5 5 0 0 0 0-9h-4Z" />
          <circle cx="7.5" cy="10.5" r="1" />
          <circle cx="10.5" cy="7.5" r="1" />
          <circle cx="15" cy="7.5" r="1" />
        </svg>
      )
    case 'music':
      return (
        <svg {...common}>
          <path d="M9 18V6l11-2v12" />
          <circle cx="6.5" cy="18" r="2.5" />
          <circle cx="17.5" cy="16" r="2.5" />
        </svg>
      )
    default:
      return (
        <svg {...common}>
          <circle cx="12" cy="12" r="9" />
          <polygon points="15.5 8.5 13.5 13.5 8.5 15.5 10.5 10.5 15.5 8.5" />
        </svg>
      )
  }
}
