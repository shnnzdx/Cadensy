import { createRoot } from 'react-dom/client'
import './probe.css'

function Baseline() {
  return <main><h1>Shared card interaction baseline</h1><section><button aria-label="Card drag handle">⠿</button><article>Activity card</article></section><section><button aria-label="Card drag handle">⠿</button><article>Target card</article></section></main>
}

createRoot(document.getElementById('root')).render(<Baseline />)
