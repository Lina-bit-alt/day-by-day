import sys
from anki.collection import Collection
col=Collection(sys.argv[1]+'/collection.anki2')
p=col._backend.compute_fsrs_params(search="", ignore_revlogs_before_ms=0, current_params=[], num_of_relearning_steps=1, health_check=False).params
c=col.decks.get_config(1); c["fsrsParams6"]=list(p); col.decks.update_config(c)
print("optimiert", [round(x,3) for x in p][:6], len(p)); col.close()
