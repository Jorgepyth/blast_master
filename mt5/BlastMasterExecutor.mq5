//+------------------------------------------------------------------+
//| BlastMasterExecutor.mq5 - programa automatico de blast_master     |
//| (spec 003: ordenes automaticas en la cuenta demo).                |
//|                                                                   |
//| Esqueleto (T58): arranca, pone el temporizador de 1 s y no hace   |
//| nada mas. No coloca, modifica ni cancela ordenes. Las tareas      |
//| siguientes agregan, en este orden: la revision al arrancar (T59), |
//| el estado cada 10 s (T60), los pedidos (T61), la lectura de las   |
//| ordenes (T62), la colocacion (T63) y la gestion (T64 a T66).      |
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
#property version     "1.00"
#property description "blast_master: ordenes de la cuenta demo (spec 003). Esqueleto: no opera."

// Version del formato de los archivos del canal (plan 2.4: version=1 es la primera linea).
#define BM_PROTOCOL_VERSION 1
// Cada cuanto corre OnTimer, en segundos (plan 1: temporizador de 1 s).
#define BM_TIMER_SECONDS    1

//+------------------------------------------------------------------+
int OnInit()
  {
   if(!EventSetTimer(BM_TIMER_SECONDS))
     {
      PrintFormat("BlastMasterExecutor: the %d s timer could not be set (error %d)", BM_TIMER_SECONDS,
                  GetLastError());
      return(INIT_FAILED);
     }
   PrintFormat("BlastMasterExecutor built %s started (protocol %d): skeleton, it does not trade",
               TimeToString(__DATE__, TIME_DATE), BM_PROTOCOL_VERSION);
   return(INIT_SUCCEEDED);
  }

//+------------------------------------------------------------------+
void OnDeinit(const int reason)
  {
   EventKillTimer();
   PrintFormat("BlastMasterExecutor stopped (reason %d)", reason);
  }

//+------------------------------------------------------------------+
void OnTimer()
  {
  }
//+------------------------------------------------------------------+
