"""YAML → pydantic. A schema that lives as data, not as a second Python model.

Copied from `lara_hpc.Assistant.utils.pydantic_tools` rather than depended upon:
this repository does not carry lara-hpc, and the function is self-contained.
The dialect is its own — `type: "List[DraftSlot]"`, resolved against models
declared in the same file — and it is chosen over JSON Schema for the one thing
that matters here: a person maintains this file by hand, and JSON Schema is not
a format anybody maintains by hand.

WHY IT EXISTS AT ALL. The draft an agent produces has to be described somewhere,
and describing it as Python classes would be a second definition of a format
`methods/model.py` already owns — one that drifts the first time a slot gains a
field. Here the description is data: `draft_schema.yaml` is read, becomes a
pydantic model, and that model is what a provider is held to.

**`get_type` evaluates the type string.** The namespace is closed
(`__builtins__` is None, only the type names below are bound), but this is still
`eval` over text from a file. It reads schemas THIS REPOSITORY ships. Pointing it
at a schema someone uploaded would be a different decision, and not one this
docstring covers.
"""

from typing import Dict, Any, List, Optional, Literal, get_args, get_origin
from datetime import datetime
from pydantic import BaseModel, Field, create_model
import re


def get_type(type_str: str, definitions: Dict[str, Any] = None) -> Any:
    from typing import Dict, Any, List, Optional, Literal, get_args, get_origin
from datetime import datetime
from pydantic import BaseModel, Field, create_model
import re


def get_type(type_str: str, definitions: Dict[str, Any] = None) -> Any:
    """
    Convertit une chaîne de type en type Python.

    Args:
        type_str: String représentant le type (ex: "str", "List[str]", "Optional[List[str]]")
        definitions: Dictionnaire de modèles déjà créés pour résoudre les références

    Returns:
        Le type Python correspondant
    """
    if definitions is None:
        definitions = {}

    # Types de base et types spéciaux
    local_vars = {
        'List': List,
        'Dict': Dict,
        'Optional': Optional,
        'Any': Any,
        'Literal': Literal,
        'str': str,
        'int': int,
        'bool': bool,
        'float': float,
        'datetime': datetime,
    }

    # Ajouter les modèles déjà définis
    local_vars.update(definitions)

    try:
        return eval(type_str, {"__builtins__": None}, local_vars)
    except Exception as e:
        raise ValueError(f"Type non reconnu: {type_str} - Erreur: {str(e)}")


def create_pydantic_model(
    name: str,
    fields: Dict[str, Any],
    definitions: Dict[str, Any] = None
) -> BaseModel:
    """
    Crée un modèle Pydantic dynamiquement à partir d'une définition en dict.

    Args:
        name: Nom du modèle à créer
        fields: Définition des champs du modèle
        definitions: Dictionnaire de modèles déjà créés (pour gérer les références)

    Returns:
        Le modèle Pydantic créé

    Exemples de définitions supportées:
        - Type simple: {"name": "str"}
        - Type avec validation: {"age": {"type": "int", "ge": 0, "le": 120"}}
        - Type optionnel: {"email": {"type": "Optional[str]", "default": None}}
        - Liste: {"tags": {"type": "List[str]"}}
        - Dict: {"metadata": {"type": "Dict[str, str]"}}
        - Référence à un autre modèle: {"user": {"type": "User"}}
    """
    if definitions is None:
        definitions = {}

    annotations = {}

    for field_name, field_def in fields.items():

        # ----------------------------
        # Cas 1 : syntaxe simple (str, dict, list) - ancienne syntaxe
        # ----------------------------
        if isinstance(field_def, str):
            annotations[field_name] = (get_type(field_def, definitions), ...)

        elif isinstance(field_def, list):
            if len(field_def) != 1:
                raise ValueError(f"Le champ de liste {field_name} doit contenir un seul type")

            item = field_def[0]
            if isinstance(item, str):
                annotations[field_name] = (List[get_type(item, definitions)], ...)
            elif isinstance(item, dict):
                sub_model = create_pydantic_model(
                    f"{name}_{field_name}_Item", item, definitions
                )
                annotations[field_name] = (List[sub_model], ...)
            else:
                raise ValueError(f"Type de liste non supporté pour {field_name}")

        # ----------------------------
        # Cas 2 : dict avec metadata (Field)
        # ----------------------------
        elif isinstance(field_def, dict) and "type" in field_def:
            type_str = field_def["type"]

            # Convertir le type
            field_type = get_type(type_str, definitions)

            # Extraire default et les kwargs de validation
            default = field_def.get("default", ...)

            # Gérer default_factory pour datetime.now, etc.
            if "default_factory" in field_def:
                default_factory_str = field_def["default_factory"]
                # Par exemple: "datetime.now"
                if default_factory_str == "datetime.now":
                    field_kwargs = {"default_factory": datetime.now}
                else:
                    # Pour d'autres cas, on pourrait évaluer mais c'est risqué
                    field_kwargs = {}
            else:
                field_kwargs = {}

            # Ajouter les autres paramètres (description, ge, le, etc.)
            for k, v in field_def.items():
                if k not in {"type", "default", "default_factory"}:
                    field_kwargs[k] = v

            if "default_factory" in field_kwargs:
                annotations[field_name] = (field_type, Field(**field_kwargs))
            else:
                annotations[field_name] = (field_type, Field(default, **field_kwargs))

        # ----------------------------
        # Cas 3 : sous-modèle imbriqué (ancien format sans "type")
        # ----------------------------
        elif isinstance(field_def, dict):
            sub_model = create_pydantic_model(
                f"{name}_{field_name}", field_def, definitions
            )
            annotations[field_name] = (sub_model, ...)

        else:
            raise ValueError(f"Définition de champ non supportée: {field_name}")

    model = create_model(name, __base__=BaseModel, **annotations)
    definitions[name] = model
    return model


def create_models_from_yaml(yaml_schema: Dict[str, Dict[str, Any]]) -> Dict[str, BaseModel]:
    """
    Crée tous les modèles Pydantic définis dans un schéma YAML.

    Cette fonction gère automatiquement les dépendances entre modèles en les créant
    dans le bon ordre.

    Args:
        yaml_schema: Dictionnaire contenant les définitions de modèles
                    Format: {"ModelName": {"field1": {...}, "field2": {...}}}

    Returns:
        Dictionnaire de modèles créés {nom: modèle}

    Exemple:
        >>> schema = {
        ...     "User": {
        ...         "name": {"type": "str"},
        ...         "age": {"type": "int", "ge": 0}
        ...     },
        ...     "Team": {
        ...         "name": {"type": "str"},
        ...         "members": {"type": "List[User]"}
        ...     }
        ... }
        >>> models = create_models_from_yaml(schema)
        >>> user = models["User"](name="John", age=30)
    """
    definitions = {}

    # Analyser les dépendances pour déterminer l'ordre de création
    dependencies = {}
    for model_name in yaml_schema.keys():
        dependencies[model_name] = _extract_model_dependencies(
            yaml_schema[model_name],
            list(yaml_schema.keys())
        )

    # Créer les modèles dans l'ordre des dépendances
    created = set()
    while len(created) < len(yaml_schema):
        made_progress = False

        for model_name in yaml_schema.keys():
            if model_name in created:
                continue

            # Vérifier si toutes les dépendances sont créées
            deps = dependencies[model_name]
            if all(dep in created or dep not in yaml_schema for dep in deps):
                # Créer le modèle
                create_pydantic_model(
                    model_name,
                    yaml_schema[model_name],
                    definitions
                )
                created.add(model_name)
                made_progress = True

        if not made_progress:
            # Dépendance circulaire ou autre problème
            remaining = set(yaml_schema.keys()) - created
            raise ValueError(
                f"Impossible de créer les modèles restants (dépendances circulaires?): {remaining}"
            )

    return definitions


def _extract_model_dependencies(fields: Dict[str, Any], model_names: List[str]) -> List[str]:
    """
    Extrait les noms de modèles référencés dans une définition de champs.

    Args:
        fields: Définition des champs d'un modèle
        model_names: Liste de tous les noms de modèles possibles

    Returns:
        Liste des noms de modèles référencés
    """
    dependencies = []

    for field_name, field_def in fields.items():
        if isinstance(field_def, dict) and "type" in field_def:
            type_str = field_def["type"]

            # Chercher des références à d'autres modèles dans le type
            # Ex: "List[SolutionProposal]" -> chercher "SolutionProposal"
            for model_name in model_names:
                if model_name in type_str:
                    dependencies.append(model_name)

    return dependencies


def load_models_from_yaml_file(yaml_file_path: str) -> Dict[str, BaseModel]:
    """
    Charge et crée tous les modèles Pydantic depuis un fichier YAML.

    Args:
        yaml_file_path: Chemin vers le fichier YAML

    Returns:
        Dictionnaire de modèles créés {nom: modèle}
    """
    import yaml

    with open(yaml_file_path, "r") as f:
        yaml_schema = yaml.safe_load(f)

    return create_models_from_yaml(yaml_schema)


if __name__ == "__main__":
    # Test de création de modèles depuis le fichier YAML
    import yaml
    from pathlib import Path

    # Chemin relatif au fichier de configuration
    config_path = Path(__file__).parent.parent.parent.parent.parent / "lara_configuration" / "Memory" / "problem_definition.yaml"

    print(f"Loading models from: {config_path}")

    if config_path.exists():
        models = load_models_from_yaml_file(str(config_path))

        print(f"\nSuccessfully created {len(models)} models:")
        for model_name, model_class in models.items():
            print(f"  - {model_name}")
            # Afficher les champs du modèle (Pydantic V2)
            if hasattr(model_class, 'model_fields'):
                print(f"    Fields: {list(model_class.model_fields.keys())}")

        # Exemple d'utilisation
        if "ProblemDefinition" in models:
            print("\nExample usage of ProblemDefinition:")
            ProblemDefinition = models["ProblemDefinition"]

            example = ProblemDefinition(
                problem_summary="Test problem",
                problem_type="geometry optimization",
                system_description="Test system",
                clarity_score=0.8,
                is_clear=True
            )
            print(f"  Created instance: {example.problem_summary}")

    else:
        print(f"Error: File not found at {config_path}")
