import Logo from "./components/Logo.jsx";
import { lazy, Suspense, useEffect, useState } from "react";
import { Routes, Route, useLocation } from "react-router-dom";
import { AppProvider, boot, bootWorld, setWorldActive, lenis } from "./lib/app.jsx";
import Ask from "./components/Ask.jsx";
import TabBar from "./components/TabBar.jsx";
import Loader from "./components/Loader.jsx";
import Nav from "./components/Nav.jsx";
import Curtain from "./components/Curtain.jsx";
import Footer from "./components/Footer.jsx";
import ErrorBoundary from "./components/ErrorBoundary.jsx";
import TunnelCanvas from "./components/TunnelCanvas.jsx";
import PageBg from "./components/PageBg.jsx";
import Home from "./pages/Home.jsx";
import Events from "./pages/Events.jsx";
import EventDetail from "./pages/EventDetail.jsx";
import Schedule from "./pages/Schedule.jsx";
import Register from "./pages/Register.jsx";
import About from "./pages/About.jsx";
import Contact from "./pages/Contact.jsx";
import Sponsors from "./pages/Sponsors.jsx";
import Login from "./pages/Login.jsx";
import Signup from "./pages/Signup.jsx";
const Profile = lazy(() => import("./pages/Profile.jsx"));
const Accommodation = lazy(() => import("./pages/Accommodation.jsx"));
import NotFound from "./pages/NotFound.jsx";

/* The home page owns the 3D world: it loads it on arrival, runs it while the page is open, and puts it to sleep on the way out. */
function HomeRoute({ ready }) {
  const [up, setUp] = useState(false);
  useEffect(() => {
    let on = true;
    bootWorld().then((w) => {
      if (!on) return;
      setWorldActive(true);
      if (w && !boot.gated && !w.assembled) w.assemble({ rewind: false });   // arrived from another page: no opening ceremony
      setUp(true);
    });
    return () => { on = false; setWorldActive(false); };
  }, []);
  return up ? <Home ready={ready} /> : <div className="loader" role="status" aria-label="Loading"><TunnelCanvas /><div className="loader__foot"><Logo className="loader__logo" alt="TechFiesta ’27" /></div></div>;
}

export default function App() {
  const { pathname } = useLocation();
  const [gated] = useState(() => (boot.gated = pathname === "/"));      // only a first visit to the home page gets the opening loader
  const [ready, setReady] = useState(false);
  useEffect(() => {
    if (gated) return;
    document.documentElement.classList.add("is-ready");               // every other page opens straight to its content
    lenis.start();
    setReady(true);
  }, []); // eslint-disable-line react-hooks/exhaustive-deps
  return (
    <AppProvider>
      {gated && <Loader onDone={() => setReady(true)} />}
      <PageBg />
      <Nav ready={ready} />
      <Curtain />
      <Ask />
      <TabBar />
      <main id="page" data-ready={ready}>
        <ErrorBoundary resetKey={pathname}>
        <Routes>
          <Route path="/" element={<HomeRoute ready={ready} />} />
          <Route path="/events" element={<Events />} />
          <Route path="/events/:slug" element={<EventDetail />} />
          <Route path="/schedule" element={<Schedule />} />
          <Route path="/register" element={<Register />} />
          <Route path="/about" element={<About />} />
          <Route path="/contact" element={<Contact />} />
          <Route path="/sponsors" element={<Sponsors />} />
          <Route path="/login" element={<Login />} />
          <Route path="/signup" element={<Signup />} />
          <Route path="/accommodation" element={<Suspense fallback={null}><Accommodation /></Suspense>} />
          <Route path="/profile" element={<Suspense fallback={null}><Profile /></Suspense>} />
          <Route path="*" element={<NotFound />} />
        </Routes>
        </ErrorBoundary>
        <Footer />
      </main>
    </AppProvider>
  );
}
