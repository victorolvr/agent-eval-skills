# Optional confirmation with generalized linear mixed models (lme4). The paired differences of
# analyze_activation.py and analyze_comparison.py are the primary analysis; a result is reported as a
# finding when both agree, as a hint when only one does.
#
# Usage:
#   Rscript scripts/glmm.R activation runs.csv ['{"A": ["low", "high"], ...}']
#   Rscript scripts/glmm.R comparison grades.csv BASELINE_ARM [human.csv]
#
# Activation: one model per error type (needed = 1 sensitivity, 0 false alarm), factors coded -1/+1 with
# their two-way interactions, case as random effect and case x configuration ("cell") as a second one.
# Without the cell term the replicas of a cell count as independent and the intervals come out too narrow;
# the likelihood-ratio test below shows whether the data need it. Odds ratio between levels = exp(2 * beta),
# conditional on the case.

suppressPackageStartupMessages(library(lme4))

args <- commandArgs(trailingOnly = TRUE)
if (length(args) < 2) stop("usage: Rscript glmm.R activation runs.csv [levels-json] | comparison grades.csv BASELINE [human.csv]")
mode <- args[1]
ctrl <- glmerControl(optimizer = "bobyqa", optCtrl = list(maxfun = 2e5))

wald <- function(m, scale = 2) {
  est <- fixef(m)
  se <- sqrt(diag(as.matrix(vcov(m))))
  data.frame(term = names(est), odds_ratio = exp(scale * est),
             ci_low = exp(scale * (est - 1.96 * se)), ci_high = exp(scale * (est + 1.96 * se)),
             p = 2 * pnorm(-abs(est / se)), row.names = NULL)
}

conditional <- function(m, a, b, s) {
  est <- fixef(m)
  V <- as.matrix(vcov(m))
  k <- intersect(c(paste0(a, ":", b), paste0(b, ":", a)), names(est))
  L <- setNames(rep(0, length(est)), names(est))
  L[a] <- 1
  L[k] <- s
  e <- sum(L * est)
  se <- sqrt(drop(t(L) %*% V %*% L))
  data.frame(effect = sprintf("%s with %s = %+d", a, b, s), odds_ratio = exp(2 * e),
             ci_low = exp(2 * (e - 1.96 * se)), ci_high = exp(2 * (e + 1.96 * se)), p = 2 * pnorm(-abs(e / se)))
}

if (mode == "activation") {
  r <- read.csv(args[2], stringsAsFactors = FALSE, colClasses = c(case_id = "character"))
  r <- subset(r, !(outcome %in% c("error", "unavailable")))
  fcols <- grep("^f_", names(r), value = TRUE)
  fcols <- fcols[vapply(fcols, function(f) length(unique(r[[f]])) == 2, logical(1))]
  if (length(fcols) == 0) stop("no two-level factor columns (f_*) in the runs file")
  levels_spec <- if (length(args) > 2) jsonlite::fromJSON(args[3]) else list()
  for (f in fcols) {
    name <- sub("^f_", "", f)
    lv <- if (!is.null(levels_spec[[name]])) levels_spec[[name]] else sort(unique(r[[f]]))
    r[[name]] <- ifelse(r[[f]] == lv[2], 1, -1)
    cat(sprintf("%s: %s = -1, %s = +1\n", name, lv[1], lv[2]))
  }
  factors <- sub("^f_", "", fcols)
  r$cell <- interaction(r$case_id, r$config, drop = TRUE)
  fixed <- if (length(factors) > 1) sprintf("(%s)^2", paste(factors, collapse = " + ")) else factors
  if (length(unique(r$target_skill)) > 1) fixed <- paste(fixed, "+ target_skill")
  for (nec in c(1, 0)) {
    d <- droplevels(subset(r, needed == nec))
    if (nrow(d) == 0) next
    cat(sprintf("\n== %s: %d runs, %d cases ==\n", if (nec == 1) "sensitivity" else "false alarm",
                nrow(d), length(unique(d$case_id))))
    m0 <- glmer(as.formula(sprintf("used ~ %s + (1 | case_id)", fixed)), data = d, family = binomial, control = ctrl)
    m1 <- glmer(as.formula(sprintf("used ~ %s + (1 | case_id) + (1 | cell)", fixed)), data = d, family = binomial, control = ctrl)
    cat("-- likelihood-ratio test: does the case x configuration term improve the fit?\n")
    print(anova(m0, m1))
    print(VarCorr(m1))
    w <- wald(m1)
    print(w[w$term %in% c(factors, grep(":", w$term, value = TRUE)), ], digits = 3)
    if (length(factors) > 1) {
      cat("-- effect of each factor at each level of another (read these when an interaction is present)\n")
      print(do.call(rbind, unlist(lapply(factors, function(a) lapply(setdiff(factors, a), function(b)
        rbind(conditional(m1, a, b, -1), conditional(m1, a, b, 1)))), recursive = FALSE)), digits = 3)
    }
  }
} else if (mode == "comparison") {
  if (length(args) < 3) stop("comparison needs the baseline arm")
  g <- read.csv(args[2], stringsAsFactors = FALSE, colClasses = c(case_id = "character", round = "character"))
  g <- subset(g, round == "1")
  if (length(args) > 3) {
    h <- read.csv(args[4], stringsAsFactors = FALSE)
    key <- paste(g$run_id, g$assertion_id)
    hk <- paste(h$run_id, h$assertion_id)
    hit <- match(key, hk)
    g$passed[!is.na(hit)] <- h$passed[hit[!is.na(hit)]]
    cat(sprintf("%d pairs graded by a person\n", sum(!is.na(hit))))
  }
  g$arm <- relevel(factor(g$arm), ref = args[3])
  m <- glmer(passed ~ arm + (1 | case_id) + (1 | assertion_id), data = g, family = binomial, control = ctrl)
  w <- wald(m, scale = 1)
  print(w[grepl("^arm", w$term), ], digits = 3)
  print(VarCorr(m))
} else {
  stop("mode must be activation or comparison")
}
