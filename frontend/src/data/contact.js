/* ─────────────────────────────────────────────────────────────
   Everything on the Contact page about the college, the people and the journey lives here.
   Edit an entry, or add one to a list, and the page follows. Leave out a field you don't have
   (a department, a time) and its line is not shown; never fill one in with a placeholder.
   Phone numbers: `phone` is what visitors read, `tel` is what their phone dials (+91…).

   Sources: people, campuses, stations, airports and distances from techfiesta.in/nmims; the campus
   address, office and hostel numbers and hours also match shirpur.nmims.edu. Road distances and times
   were checked against OpenStreetMap routing (OSRM) in December 2026. They are driving routes to the
   campus, not straight lines, and the times allow for no traffic or stops.
   Nashik airport is not on the reference page: its distance and time come from the same OSRM routing.
   ───────────────────────────────────────────────────────────── */
export const COLLEGE = {
  name: "SVKM’s NMIMS, Shirpur Campus",
  address: ["SVKM’s NMIMS, Mukesh Patel Technology Park,", "Babulde, Bank of Tapi River,", "Mumbai-Agra Road,", "Shirpur, Dhule,", "Maharashtra – 425405."],
  phones: [
    { label: "Campus office", phone: "02563 295545", tel: "+912563295545" },
    { label: "Campus office, second line", phone: "02563 295546", tel: "+912563295546" },
    { label: "Hostel, 24 hours", phone: "+91 88067 59888", tel: "+918806759888" }
  ],
  email: "shirpur@nmims.edu",
  hours: "10 am to 1 pm and 2 pm to 6 pm, except Sundays and public holidays"
};

/** `from` is the starting point handed to Google Maps. Shirpur is the destination, so it is never listed. */
export const CAMPUSES = [
  { city: "Mumbai", name: "NMIMS Mumbai", from: "NMIMS, V. L. Mehta Road, Vile Parle West, Mumbai 400056", km: 375, time: "about 4½ hours" },
  { city: "Navi Mumbai", name: "NMIMS Navi Mumbai", from: "NMIMS Navi Mumbai, Sector 33, Kharghar, Navi Mumbai 410210", km: 370, time: "about 4½ hours" },
  { city: "Indore", name: "NMIMS Indore", from: "NMIMS Indore, Super Corridor, Bada Bangarda, Indore 453112", km: 215, time: "about 2¾ hours" },
  { city: "Dhule", name: "NMIMS Dhule", from: "NMIMS Dhule", km: 50, time: "about 42 minutes" },
  { city: "Bengaluru", name: "NMIMS Bengaluru", from: "NMIMS Bengaluru, Bannerghatta Road, Bengaluru", km: 1110, time: "about 13½ hours" },
  { city: "Hyderabad", name: "NMIMS Hyderabad", place: "Jadcherla, Hyderabad", from: "NMIMS Hyderabad, Polepally SEZ, Jadcherla, Telangana 509301", km: 785, time: "about 9½ hours" },
  { city: "Chandigarh", name: "NMIMS Chandigarh", from: "NMIMS Chandigarh, Education City, Sarangpur, Chandigarh 160014", km: 1215, time: "about 14 hours" },
  { city: "Ahmedabad", name: "NMIMS Ahmedabad", place: "Sanand, Ahmedabad", from: "NMIMS Ahmedabad, Sanand, Gujarat", km: 405, time: "about 5 hours" }
];

export const STATIONS = [
  { name: "Nardana", code: "NDN", place: "Nardana, Dhule district", km: 19.5, time: "about 18 min", note: "The nearest station, across the Tapi bridge.", from: "Nardana railway station" },
  { name: "Dhule", code: "DHI", place: "Dhule", km: 49, time: "about 41 min", note: "Straight up NH-52.", from: "Dhule railway station" },
  { name: "Jalgaon Junction", code: "JL", place: "Jalgaon", km: 104, time: "about 1 h 23 min", note: "Most long-distance trains stop here.", from: "Jalgaon Junction railway station" }
];

export const AIRPORTS = [
  { name: "Jalgaon Airport", code: "JLG", place: "Jalgaon", km: 112, time: "about 1 h 31 min", note: "The nearest airport, with few flights.", from: "Jalgaon Airport" },
  { name: "Nashik International Airport", code: "ISK", place: "Ozar, Nashik", km: 187, time: "about 2 h 15 min", note: "Daily flights to several big cities.", from: "Nashik International Airport, Ozar" },
  { name: "Devi Ahilya Bai Holkar Airport", code: "IDR", place: "Indore", km: 215, time: "about 2 h 42 min", note: "Further away, with many more flights.", from: "Devi Ahilya Bai Holkar Airport, Indore" }
];

/** Add `dept: "…"` to show a department. */
export const FACULTY = [
  { name: "Dr Suyog Pande", role: "Faculty coordinator", phone: "+91 99606 74355", tel: "+919960674355" },
  { name: "Dr Atul Dusane", role: "Faculty coordinator", phone: "+91 75888 16387", tel: "+917588816387" },
  { name: "Dr Suraj Patil", role: "Faculty coordinator", phone: "+91 97657 20693", tel: "+919765720693" },
  { name: "Dr Prashant Udawant", role: "Faculty coordinator", phone: "+91 83903 54302", tel: "+918390354302" }
];

export const EXECUTIVES = [
  { name: "Arindam Gogoi", role: "President", phone: "+91 69133 47776", tel: "+916913347776" },
  { name: "Jay Naik", role: "Vice President", phone: "+91 93744 88770", tel: "+919374488770" },
  { name: "Jiya Patel", role: "Joint Secretary", phone: "+91 97270 87653", tel: "+919727087653" },
  { name: "Amishka Vijay", role: "Joint Secretary", phone: "+91 89495 88788", tel: "+918949588788" }
];

export const EMAILS = [
  { label: "Sponsorship", email: "nmims.sponsorship@techfiesta.in" },
  { label: "Registration Issue and Technical Support", email: "nmims.support@techfiesta.in" },
  { label: "General Enquiries and Event Related Information", email: "nmims.info@techfiesta.in" }
];

const DESTINATION = "SVKM's NMIMS, Mukesh Patel Technology Park, Babulde, Shirpur, Dhule, Maharashtra 425405";
/** Google Maps directions to the campus. With no `from`, the visitor types their own starting point. */
export const directions = (from) => `https://www.google.com/maps/dir/?api=1${from ? `&origin=${encodeURIComponent(from)}` : ""}&destination=${encodeURIComponent(DESTINATION).replace(/'/g, "%27")}`;
