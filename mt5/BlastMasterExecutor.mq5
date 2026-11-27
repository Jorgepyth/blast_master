//+------------------------------------------------------------------+
//| BlastMasterExecutor.mq5 - programa automatico de blast_master     |
//| (spec 003: ordenes automaticas en la cuenta demo).                |
//|                                                                   |
//| Al arrancar (T59) revisa que la cuenta sea demo y que no corra    |
//| otra copia para la misma cuenta; si algo falla, no arranca y deja |
//| el motivo en el log. Despues escribe el estado cada 10 s (T60),   |
//| responde cada segundo los pedidos de velas y transacciones (T61), |
//| lee las ordenes con sus verificaciones (T62), coloca las dos      |
//| mitades, cierra la que no quede con stop y objetivo (T63) y lleva |
//| el stop de la mitad B a la entrada (T64), tambien con una mitad   |
//| sola y despues de un reinicio (T65). En la cuenta demo coloca y   |
//| cierra desde T76 (BM_DEMO_PLACEMENT_ENABLED en Trade.mqh, 1.12);  |
//| solo si blast_master escribe una orden (modo confirm o auto).     |
//| Desde T66 anuncia tambien los cierres del broker y los cambios a  |
//| mano.                                                             |
//|                                                                   |
//| El protocolo con blast_master (archivos key=value en              |
//| Common\Files\BlastMaster\<cuenta>\) esta en                       |
//| specs/003-ordenes-mt5/plan.md, seccion 2.4. Ningun activo ni      |
//| numero de cuenta esta escrito en el codigo (plan, decision T26).  |
//|                                                                   |
//| Archivo en ASCII a proposito, sin tildes: MetaEditor lee un       |
//| archivo sin marca de codificacion como ANSI.                      |
//+------------------------------------------------------------------+
#property copyright   "blast_master"
#property version     "1.12"
#property description "blast_master: ordenes de la cuenta demo (spec 003). En la demo todavia no opera."

#include <BlastMaster/Magic.mqh>
#include <BlastMaster/Channel.mqh>
#include <BlastMaster/Status.mqh>
#include <BlastMaster/Requests.mqh>
#include <BlastMaster/Orders.mqh>

// Cada cuanto corre OnTimer, en segundos (plan 1: temporizador de 1 s).
#define BM_TIMER_SECONDS    1

// Apagado de emergencia desde el programa (RF-53, T76c): encendido, no se coloca ninguna orden nueva; las posiciones
// abiertas siguen con su stop y su objetivo. Sirve aunque el canal o blast_master no respondan. Cambiarlo en
// Propiedades del programa (F7) reinicia el programa y toma el valor nuevo.
input bool     InpKillSwitch            = false;  // Apagado de emergencia: no coloca ordenes nuevas (RF-53)

// Entradas solo para las pruebas del probador (T63 a T67). Fuera del probador no hacen nada.
// T63: las mitades salen sin stop ni objetivo y no se les ponen, para ver el cierre con protection_failed.
// T64: segundos de espera desde el cierre de la mitad A antes de gestionar la mitad B, para ver breakeven_missed.
// T65: la mitad A no se envia (mitad B sola), y un rato en que el programa no hace nada, como si MetaTrader estuviera
// cerrado, para ver que al volver retoma la gestion sin repetir nada.
// T66: el plan elegido sale con el doble del volumen maximo del activo, para ver el rechazo del broker.
// T67: el golden master; suelta las ordenes de golden\ a su hora (tools/golden_master.py --schedule).
// T76a: escrituras de eventos que fallan y cola descartada; T76b: sin velas.
input group "Solo probador (pruebas de T63 a T76)"
input bool     InpTesterNoProtection    = false;  // Probador: colocar sin stop ni objetivo (prueba de T63)
input int      InpTesterBreakevenDelayS = 0;      // Probador: espera antes de gestionar la mitad B, en s (prueba de T64)
input bool     InpTesterOnlyHalfB       = false;  // Probador: no enviar la mitad A (prueba de T65)
input datetime InpTesterDownFrom        = 0;      // Probador: desde cuando el programa no hace nada (prueba de T65)
input int      InpTesterDownMinutes     = 0;      // Probador: cuantos minutos no hace nada (prueba de T65)
input long     InpTesterRejectPlan      = 0;      // Probador: plan enviado con volumen de mas (prueba de T66)
input bool     InpTesterGolden          = false;  // Probador: golden master, ordenes de golden\ (T67)
input int      InpTesterEventFailures   = 0;      // Probador: las primeras N escrituras de eventos fallan (T76a)
input bool     InpTesterDropQueue       = false;  // Probador: la cola de eventos se descarta, como un reinicio (T76a)
input bool     InpTesterNoCandles       = false;  // Probador: sin velas de 1 minuto, para touch_unknown (T76b)

int    g_lock    = INVALID_HANDLE;  // candado de una sola copia por cuenta (RF-27)
long   g_login   = 0;               // la cuenta con la que arranco
string g_channel = "";              // BlastMaster\<cuenta>, dentro de Common\Files
bool   g_started = false;           // pasaron las revisiones de arranque
ulong  g_status_ms = 0;             // cuando se escribio el ultimo estado (GetTickCount64)
ulong  g_problem_ms = 0;            // cuando se aviso el ultimo problema del estado
ulong  g_request_problem_ms = 0;    // cuando se aviso el ultimo pedido que no se pudo responder
bool   g_had_tick = false;          // en el probador, las ordenes se atienden despues del primer tick
bool   g_tester_down = false;       // en la prueba de T65, dentro del rato en que el programa no hace nada

//+------------------------------------------------------------------+
//| Revisiones de arranque (T59; RF-22, RF-27, RF-35). Un cambio de   |
//| cuenta en MetaTrader vuelve a llamar a OnInit, y por lo tanto a   |
//| esta funcion, con la cuenta nueva.                                |
//+------------------------------------------------------------------+
bool BmStart(string &reason)
  {
   bool tester = (bool)MQLInfoInteger(MQL_TESTER);
   g_login = AccountInfoInteger(ACCOUNT_LOGIN);
   if(!tester && AccountInfoInteger(ACCOUNT_TRADE_MODE) != ACCOUNT_TRADE_MODE_DEMO)
     {
      reason = StringFormat("account %I64d is not a demo account: this program only runs on the demo account "
                            "(spec 003, RF-22)", g_login);
      return(false);
     }
   g_channel = BmChannelDir(g_login);
   if(!tester)
     {
      g_lock = BmLockAcquire(g_channel, ChartID());
      if(g_lock == INVALID_HANDLE)
        {
         reason = StringFormat("another copy is already running for account %I64d (%s\\%s is taken, error %d)",
                               g_login, g_channel, BM_LOCK_FILE, GetLastError());
         return(false);
        }
     }
   int own = 0, others = 0;
   for(int i = PositionsTotal() - 1; i >= 0; i--)
     {
      if(PositionGetTicket(i) == 0)
         continue;
      if(BmIsOwnMagic(PositionGetInteger(POSITION_MAGIC)))
         own++;
      else
         others++;
     }
   PrintFormat("BlastMasterExecutor started for account %I64d (%s, %s), channel Common\\Files\\%s, protocol %d. "
               "Own magic numbers %I64d to %I64d: %d own positions, %d others left alone (RF-35). %s",
               g_login, tester ? "tester" : "demo", AccountInfoString(ACCOUNT_SERVER), g_channel,
               BM_PROTOCOL_VERSION, BM_MAGIC_BASE, BM_MAGIC_BASE + BM_MAGIC_SPAN - 1, own, others,
               BmTradingAllowed(tester) ? "It places orders." : "It does not trade on the demo account yet (T76).");
   if(InpTesterBreakevenDelayS != 0)
      PrintFormat(tester ? "BlastMasterExecutor: InpTesterBreakevenDelayS is %d: half B waits that long after half A "
                           "closes (T64 test)" : "BlastMasterExecutor: InpTesterBreakevenDelayS (%d) only works in the "
                           "tester: ignored", InpTesterBreakevenDelayS);
   if(InpTesterNoProtection)
      Print(tester ? "BlastMasterExecutor: InpTesterNoProtection is on: orders go out without stop and target (T63 "
                     "test)" : "BlastMasterExecutor: InpTesterNoProtection only works in the tester: ignored");
   if(InpTesterOnlyHalfB)
      Print(tester ? "BlastMasterExecutor: InpTesterOnlyHalfB is on: half A is not sent (T65 test)"
                   : "BlastMasterExecutor: InpTesterOnlyHalfB only works in the tester: ignored");
   if(InpTesterDownMinutes > 0)
      PrintFormat(tester ? "BlastMasterExecutor: down from %s for %d minutes (T65 test)"
                         : "BlastMasterExecutor: InpTesterDownFrom %s and InpTesterDownMinutes %d only work in the "
                           "tester: ignored", TimeToString(InpTesterDownFrom, TIME_DATE | TIME_SECONDS),
                  InpTesterDownMinutes);
   g_bm_tester_reject_plan = tester ? InpTesterRejectPlan : 0;
   if(InpTesterRejectPlan != 0)
      PrintFormat(tester ? "BlastMasterExecutor: plan %I64d goes out with twice the maximum volume (T66 test)"
                         : "BlastMasterExecutor: InpTesterRejectPlan (%I64d) only works in the tester: ignored",
                  InpTesterRejectPlan);
   if(InpTesterGolden)              // antes de leer lo ya anunciado: en el probador los numeros de transaccion
      PrintFormat(tester ? "BlastMasterExecutor: golden master: %d orders in golden\\ (T67)"   // se repiten
                         : "BlastMasterExecutor: InpTesterGolden only works in the tester: ignored (%d)",
                  tester ? BmGoldenLoad(g_channel) : 0);
   BmLoadReported(g_channel);
   g_bm_kill_switch_param = InpKillSwitch;
   if(InpKillSwitch)
      Print("BlastMasterExecutor: InpKillSwitch is on: no new order will be placed (RF-53, T76c)");
   g_bm_tester_event_failures = tester ? InpTesterEventFailures : 0;
   g_bm_tester_drop_queue = tester && InpTesterDropQueue;
   g_bm_tester_no_candles = tester && InpTesterNoCandles;
   if(g_bm_tester_event_failures > 0 || g_bm_tester_drop_queue || g_bm_tester_no_candles)
      PrintFormat("BlastMasterExecutor: tester switches: %d event writes fail, drop the queue %s, no candles %s (T76)",
                  g_bm_tester_event_failures, g_bm_tester_drop_queue ? "yes" : "no", g_bm_tester_no_candles ? "yes" : "no");
   g_started = true;
   g_status_ms = 0;                 // el primer estado sale en la proxima vuelta del temporizador
   return(true);
  }

//+------------------------------------------------------------------+
int OnInit()
  {
   if(!EventSetTimer(BM_TIMER_SECONDS))
     {
      PrintFormat("BlastMasterExecutor did not start: the %d s timer could not be set (error %d)", BM_TIMER_SECONDS,
                  GetLastError());
      return(INIT_FAILED);
     }
   if(AccountInfoInteger(ACCOUNT_LOGIN) == 0)   // la terminal todavia no sabe la cuenta: se revisa en OnTimer
     {
      Print("BlastMasterExecutor: waiting for the account before the start checks");
      return(INIT_SUCCEEDED);
     }
   string reason;
   if(!BmStart(reason))
     {
      PrintFormat("BlastMasterExecutor did not start: %s", reason);
      EventKillTimer();
      return(INIT_FAILED);
     }
   return(INIT_SUCCEEDED);
  }

//+------------------------------------------------------------------+
void OnDeinit(const int reason)
  {
   EventKillTimer();
   BmLockRelease(g_lock);
   g_started = false;
   if(g_login != 0)
      PrintFormat("BlastMasterExecutor stopped for account %I64d (reason %d)", g_login, reason);
  }

//+------------------------------------------------------------------+
void OnTimer()
  {
   if(!g_started)
     {
      if(AccountInfoInteger(ACCOUNT_LOGIN) == 0)
         return;
      string reason;
      if(!BmStart(reason))
        {
         PrintFormat("BlastMasterExecutor did not start: %s", reason);
         ExpertRemove();
        }
      return;
     }
   bool tester = (bool)MQLInfoInteger(MQL_TESTER);
   if(tester && InpTesterDownMinutes > 0 && InpTesterDownFrom != 0)
     {
      datetime clock = TimeCurrent();
      bool down = clock >= InpTesterDownFrom && clock < InpTesterDownFrom + InpTesterDownMinutes * 60;
      if(down != g_tester_down)
        {
         g_tester_down = down;
         int own = 0;
         for(int i = 0; i < PositionsTotal(); i++)
            if(PositionGetTicket(i) != 0 && BmIsOwnMagic(PositionGetInteger(POSITION_MAGIC)))
               own++;
         PrintFormat(down ? "BlastMasterExecutor: down (T65 test): it does nothing until %s"
                          : "BlastMasterExecutor: back after being down until %s (T65 test): %d own positions, "
                            "rebuilt from the account", TimeToString(InpTesterDownFrom + InpTesterDownMinutes * 60,
                                                                      TIME_DATE | TIME_SECONDS), own);
        }
      if(down)
         return;
     }
   ulong now = GetTickCount64();
   if(g_status_ms == 0 || now - g_status_ms >= (ulong)BM_STATUS_SECONDS * 1000)
     {
      g_status_ms = now;
      string problem;
      if(!BmWriteStatus(g_channel, problem) && (g_problem_ms == 0 || now - g_problem_ms >= 60000))
        {
         g_problem_ms = now;                  // a lo sumo un aviso por minuto
         PrintFormat("BlastMasterExecutor: %s", problem);
        }
     }
   BmFlushEvents(g_channel);                    // los eventos que no se pudieron escribir (T76a)
   bool golden = tester && InpTesterGolden;
   string request_problem;
   if(!golden)                      // en el golden master nadie hace pedidos: no se mira la carpeta cada segundo
      BmAnswerRequests(g_channel, request_problem);
   if(request_problem != "" && (g_request_problem_ms == 0 || now - g_request_problem_ms >= 60000))
     {
      g_request_problem_ms = now;
      PrintFormat("BlastMasterExecutor: request not answered: %s", request_problem);
     }
   if(tester && !g_had_tick)        // en el probador el tiempo corre con los ticks: antes, el mercado figura cerrado
      return;
   int released = golden ? BmGoldenRelease(g_channel) : 0;
   bool no_protection = tester && InpTesterNoProtection;
   if(!golden || released > 0)      // en el golden master solo entran las ordenes que suelta el calendario
      BmProcessInstructions(g_channel, g_login, tester, !no_protection, tester && InpTesterOnlyHalfB);
   if(BmTradingAllowed(tester))
     {
      BmGuardProtection(g_channel, no_protection);
      BmManageHalfB(g_channel, tester ? InpTesterBreakevenDelayS : 0);
      BmReportCloses(g_channel);
      BmReportManualChanges(g_channel);
     }
  }

//+------------------------------------------------------------------+
void OnTick()
  {
   g_had_tick = true;
  }
//+------------------------------------------------------------------+
