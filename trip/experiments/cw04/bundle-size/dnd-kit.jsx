import { createRoot } from 'react-dom/client'
import { DragDropProvider, DragOverlay, useDraggable, useDroppable } from '@dnd-kit/react'
import { PointerActivationConstraints, PointerSensor } from '@dnd-kit/dom'
import './probe.css'

function Card({ id, label }) {
  const data = { cardId: id, cardType: 'activity' }
  const drag = useDraggable({ id, type: 'activity', data })
  const drop = useDroppable({ id: `drop-${id}`, type: 'activity', accept: 'activity', data })
  return <section ref={node => { drag.ref(node); drop.ref(node) }}><button ref={drag.handleRef} aria-label={`Drag ${label}`}>⠿</button><article>{label}</article></section>
}

function App() {
  return <main><h1>dnd-kit interaction probe</h1><DragDropProvider sensors={defaults => [...defaults.filter(sensor => sensor !== PointerSensor), PointerSensor.configure({ activationConstraints: [new PointerActivationConstraints.Distance({ value: 5 })] })]}><Card id="one" label="Activity card"/><Card id="two" label="Target card"/><DragOverlay /></DragDropProvider></main>
}

createRoot(document.getElementById('root')).render(<App />)
