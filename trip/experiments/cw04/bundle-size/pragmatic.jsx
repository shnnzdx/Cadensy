import { useEffect, useRef } from 'react'
import { createRoot } from 'react-dom/client'
import { draggable, dropTargetForElements, monitorForElements } from '@atlaskit/pragmatic-drag-and-drop/element/adapter'
import { autoScrollForElements } from '@atlaskit/pragmatic-drag-and-drop-auto-scroll/element'
import { attachClosestEdge } from '@atlaskit/pragmatic-drag-and-drop-hitbox/closest-edge'
import './probe.css'

function App() {
  const root = useRef(null)
  useEffect(() => {
    const cleanups = [monitorForElements({ element: root.current, onDrop: () => {} }), autoScrollForElements({ element: root.current })]
    for (const element of root.current.querySelectorAll('[data-card]')) {
      const data = { cardId: element.dataset.card, cardType: 'activity' }
      cleanups.push(draggable({ element: element.querySelector('button'), getInitialData: () => data }))
      cleanups.push(dropTargetForElements({ element, canDrop: ({ source }) => source.data.cardType === 'activity', getData: ({ input }) => attachClosestEdge(data, { element, input, allowedEdges: ['top', 'bottom'] }) }))
    }
    return () => cleanups.reverse().forEach(cleanup => cleanup())
  }, [])
  return <main ref={root}><h1>Pragmatic interaction probe</h1><section data-card="one"><button aria-label="Drag Activity card">⠿</button><article>Activity card</article></section><section data-card="two"><button aria-label="Drag Target card">⠿</button><article>Target card</article></section></main>
}

createRoot(document.getElementById('root')).render(<App />)
