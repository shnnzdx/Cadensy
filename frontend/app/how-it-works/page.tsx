import CreateTripLink from "../CreateTripLink";
import { Footer, Header } from "../page";
import Responsibilities from "./Responsibilities";
import { planningFlowSteps } from "../../../shared/tripsync-product-content.js";

export default function HowItWorks() {
  return <main className="how-page-main"><Header />
    <section className="subhero shell"><p className="eyebrow">HOW CADENSY WORKS</p><h1>Different needs.<br />One shared plan.</h1><CreateTripLink className="button dark" label="Create a trip" /></section>
    <section className="flow shell">
      {planningFlowSteps.map((step) => <article className="flow-step" id={step.title.toLowerCase()} key={step.number}><div className="flow-copy"><span>{step.number}</span><h2>{step.title}</h2><p>{step.text}</p></div><div className={`product-video-frame flow-image tone-${((Number(step.number)-1)%4)+1}`}><video autoPlay muted loop playsInline preload="metadata" aria-label={step.productView}><source src={step.videoSrc} type="video/mp4" /></video></div></article>)}
    </section>
    <Responsibilities />
    <section className="final-cta" data-header-theme="dark"><div className="shell"><p className="eyebrow">READY TO PLAN TOGETHER</p><h2>Different needs.<br />One shared plan.</h2><CreateTripLink className="button light" label="Create a trip" /></div></section><Footer />
  </main>;
}
