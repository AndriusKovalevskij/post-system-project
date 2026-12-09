// Lithuanian labels for the values the API returns in English.
export const STATUS = {
  created: ["Sukurta", ""],
  accepted: ["Priimta", "info"],
  in_transit: ["Kelyje", "info"],
  at_sorting_center: ["Rūšiuojama centre", "info"],
  arrived_at_terminal: ["Atvyko į terminalą", "warn"],
  out_for_delivery: ["Pristatoma", "warn"],
  in_locker: ["Paštomate", "warn"],
  delivered: ["Pristatyta", "go"],
  returned: ["Grąžinta", "bad"],
};
export const ROLE = {
  client: "Klientas", courier: "Kurjeris", operator: "Operatorius",
  sorter: "Rūšiuotojas", admin: "Administratorius",
};
export const CLAIM_TYPE = { late: "Pavėluota siunta", damaged: "Pažeista siunta", lost: "Dingusi siunta" };
export const CLAIM_STATUS = {
  submitted: ["Pateikta", "warn"], confirmed: ["Patvirtinta", "info"],
  rejected: ["Atmesta", "bad"], resolved: ["Išspręsta", "go"],
};
export const VISIBILITY = {
  anyone: "Visi, turintys numerį",
  sender_recipient: "Siuntėjas ir gavėjas",
  sender_only: "Tik siuntėjas",
};
export const SIZE = { S: "S (iki 2 kg)", M: "M (iki 10 kg)", L: "L (iki 30 kg)" };
export const MAX_KG = { S: 2, M: 10, L: 30 };
export const DISPATCH_KIND = { pickup: "Į rūšiavimo centrą", trunk: "Tarp centrų", delivery: "Į terminalą" };
export const DISPATCH_STATUS = { in_transit: ["Kelyje", "info"], received: ["Priimtas", "go"] };
export const RESERVATION = {
  active: "Rezervuotas", occupied: "Siunta langelyje", released: "Atlaisvintas",
  cancelled: "Atšauktas", expired: "Pasibaigęs",
};

// Same state machine as the server (app/services/parcels.py). The server stays the authority.
export const TRANSITIONS = {
  created: ["accepted", "returned"],
  accepted: ["in_transit", "returned"],
  in_transit: ["at_sorting_center", "arrived_at_terminal", "returned"],
  at_sorting_center: ["in_transit", "returned"],
  arrived_at_terminal: ["out_for_delivery", "in_locker", "returned"],
  out_for_delivery: ["delivered", "arrived_at_terminal", "returned"],
  in_locker: ["delivered", "returned"],
  delivered: [], returned: [],
};
// Batches own these statuses; couriers must use dispatches (operators and admins may override).
export const LOGISTICS = ["accepted", "in_transit", "at_sorting_center", "arrived_at_terminal"];

export function facilityName(name) {
  return String(name || "")
    .replace(/\s+sorting centre$/i, " rūšiavimo centras")
    .replace(/\s+terminal$/i, " terminalas");
}
